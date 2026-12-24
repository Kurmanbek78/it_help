import shutil
import tempfile
from datetime import timedelta
from io import BytesIO

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .models import Attachment, Category, Comment, Location, Ticket, TicketHistory, User

PASSWORD = "Pass12345"


def make_test_image(name="photo.png"):
    buffer = BytesIO()
    Image.new("RGB", (40, 40), color="#1f4f8f").save(buffer, format="PNG")
    return SimpleUploadedFile(name, buffer.getvalue(), content_type="image/png")


class FixDeskTests(TestCase):
    def setUp(self):
        self.media_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_dir, True)
        override = override_settings(MEDIA_ROOT=self.media_dir)
        override.enable()
        self.addCleanup(override.disable)

        self.applicant = User.objects.create_user("student1", password=PASSWORD, role=User.Role.APPLICANT)
        self.other = User.objects.create_user("student2", password=PASSWORD, role=User.Role.APPLICANT)
        self.dispatcher = User.objects.create_user("dispatcher1", password=PASSWORD, role=User.Role.DISPATCHER)
        self.executor = User.objects.create_user("executor1", password=PASSWORD, role=User.Role.EXECUTOR)
        self.other_executor = User.objects.create_user("executor2", password=PASSWORD, role=User.Role.EXECUTOR)
        self.admin_user = User.objects.create_superuser("admin1", "admin@example.com", PASSWORD)

        self.location = Location.objects.create(building="Корпус 1", room="204")
        self.category = Category.objects.create(name="Проекторы и экраны")
        self.ticket = Ticket.objects.create(
            title="Проектор",
            description="Нет изображения на экране",
            location=self.location,
            category=self.category,
            priority=Ticket.Priority.MEDIUM,
            author=self.applicant,
        )
        TicketHistory.objects.create(
            ticket=self.ticket,
            actor=self.applicant,
            old_status="",
            new_status=Ticket.Status.NEW,
            note="Заявка создана",
        )

    def login(self, username):
        self.client.login(username=username, password=PASSWORD)

    def assign_ticket(self, executor=None, priority=Ticket.Priority.HIGH):
        self.login("dispatcher1")
        return self.client.post(
            reverse("ticket_assign", args=[self.ticket.pk]),
            {"assignee": (executor or self.executor).pk, "priority": priority},
        )

    # ---------- 1. Полный цикл, история, updated_at, resolved_at ----------

    def test_full_workflow_and_history(self):
        self.assign_ticket(priority=Ticket.Priority.HIGH)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.ASSIGNED)
        self.assertEqual(self.ticket.assignee, self.executor)
        self.assertEqual(self.ticket.priority, Ticket.Priority.HIGH)

        self.login("executor1")
        self.client.post(reverse("ticket_start", args=[self.ticket.pk]))
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.IN_PROGRESS)

        self.client.post(reverse("ticket_resolve", args=[self.ticket.pk]), {"note": "Заменили кабель HDMI"})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.RESOLVED)
        self.assertIsNotNone(self.ticket.resolved_at)

        self.login("student1")
        self.client.post(reverse("ticket_confirm", args=[self.ticket.pk]))
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.CLOSED)

        statuses = list(self.ticket.history.values_list("new_status", flat=True))
        self.assertEqual(
            statuses,
            [
                Ticket.Status.NEW,
                Ticket.Status.ASSIGNED,
                Ticket.Status.IN_PROGRESS,
                Ticket.Status.RESOLVED,
                Ticket.Status.CLOSED,
            ],
        )

    def test_change_status_updates_updated_at(self):
        old_time = timezone.now() - timedelta(hours=5)
        Ticket.objects.filter(pk=self.ticket.pk).update(updated_at=old_time)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.updated_at, old_time)

        self.ticket.change_status(
            Ticket.Status.ASSIGNED,
            self.dispatcher,
            "Назначена",
            extra_updates={"assignee": self.executor},
        )
        self.ticket.refresh_from_db()
        self.assertGreater(self.ticket.updated_at, old_time)

    # ---------- 2. Отклонение, возврат и очистка resolved_at ----------

    def test_reject_requires_reason(self):
        self.login("dispatcher1")
        self.client.post(reverse("ticket_reject", args=[self.ticket.pk]), {"note": "   "})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.NEW)

        self.client.post(reverse("ticket_reject", args=[self.ticket.pk]), {"note": "Дубль другой заявки"})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.REJECTED)
        self.assertEqual(self.ticket.history.last().note, "Дубль другой заявки")

    def test_resolve_requires_note(self):
        self.assign_ticket()
        self.login("executor1")
        self.client.post(reverse("ticket_start", args=[self.ticket.pk]))
        self.client.post(reverse("ticket_resolve", args=[self.ticket.pk]), {"note": ""})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.IN_PROGRESS)
        self.assertIsNone(self.ticket.resolved_at)

    def test_reopen_requires_reason_clears_resolved_at_and_rereport_uses_last_time(self):
        self.assign_ticket()
        self.login("executor1")
        self.client.post(reverse("ticket_start", args=[self.ticket.pk]))
        self.client.post(reverse("ticket_resolve", args=[self.ticket.pk]), {"note": "Первая попытка"})
        self.ticket.refresh_from_db()
        first_resolved = self.ticket.resolved_at
        self.assertIsNotNone(first_resolved)

        # Без причины вернуть нельзя
        self.login("student1")
        self.client.post(reverse("ticket_reopen", args=[self.ticket.pk]), {"note": " "})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.RESOLVED)
        self.assertEqual(self.ticket.resolved_at, first_resolved)

        # С причиной возвращается в работу и resolved_at очищается
        self.client.post(reverse("ticket_reopen", args=[self.ticket.pk]), {"note": "Снова мигает"})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.IN_PROGRESS)
        self.assertIsNone(self.ticket.resolved_at)

        # Повторное решение ставит новое время resolved_at
        self.login("executor1")
        self.client.post(reverse("ticket_resolve", args=[self.ticket.pk]), {"note": "Заменили лампу"})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.RESOLVED)
        self.assertGreaterEqual(self.ticket.resolved_at, first_resolved)

        # Отчёт использует время последнего решения и исключает нерешённые заявки
        Ticket.objects.create(
            title="Нерешённая",
            description="Без решения",
            location=self.location,
            category=self.category,
            author=self.applicant,
        )
        self.login("dispatcher1")
        report_resp = self.client.get(reverse("report"))
        self.assertEqual(report_resp.context["open_count"], 1)
        self.assertEqual(report_resp.context["resolved_count"], 1)
        expected = self.ticket.resolved_at - self.ticket.created_at
        self.assertEqual(report_resp.context["average"], expected)

    # ---------- 3. Запрещённые переходы и двойная смена статуса ----------

    def test_forbidden_transitions(self):
        with self.assertRaises(ValidationError):
            self.ticket.change_status(Ticket.Status.IN_PROGRESS, self.executor, "Прыжок")
        with self.assertRaises(ValidationError):
            self.ticket.change_status(Ticket.Status.RESOLVED, self.executor, "Сразу решена")

        self.ticket.change_status(Ticket.Status.REJECTED, self.dispatcher, "Отказ")
        with self.assertRaises(ValidationError):
            self.ticket.change_status(Ticket.Status.ASSIGNED, self.dispatcher, "Вернуть")

    def test_double_status_change_only_applies_once(self):
        copy1 = Ticket.objects.get(pk=self.ticket.pk)
        copy2 = Ticket.objects.get(pk=self.ticket.pk)
        history_before = self.ticket.history.count()

        copy1.change_status(
            Ticket.Status.ASSIGNED,
            self.dispatcher,
            "Первое назначение",
            extra_updates={"assignee": self.executor},
        )
        with self.assertRaises(ValidationError):
            copy2.change_status(
                Ticket.Status.ASSIGNED,
                self.dispatcher,
                "Второе назначение",
                extra_updates={"assignee": self.other_executor},
            )

        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.assignee, self.executor)
        self.assertEqual(self.ticket.history.count(), history_before + 1)

    # ---------- 4. Права доступа: чужие заявки, фото, комментарии ----------

    def test_foreign_student_cannot_access_ticket_photo_or_comment(self):
        attachment = Attachment.objects.create(ticket=self.ticket, file=make_test_image())
        self.login("student2")

        self.assertEqual(self.client.get(reverse("ticket_detail", args=[self.ticket.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("attachment_file", args=[attachment.pk])).status_code, 403)
        self.assertEqual(
            self.client.post(reverse("ticket_comment", args=[self.ticket.pk]), {"text": "Чужой комментарий"}).status_code,
            403,
        )
        self.assertEqual(Comment.objects.count(), 0)

    def test_executor_only_sees_assigned_and_cannot_self_assign(self):
        self.assign_ticket(executor=self.executor)

        # Другой исполнитель не видит и не может открыть/начать чужую задачу
        self.login("executor2")
        response = self.client.get(reverse("ticket_list"))
        self.assertNotIn(self.ticket, response.context["page"].object_list)
        self.assertContains(response, "Вам пока не назначено ни одной заявки.")
        self.assertEqual(self.client.get(reverse("ticket_detail", args=[self.ticket.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("ticket_start", args=[self.ticket.pk])).status_code, 403)

        # Исполнитель не может назначать сам себя или отклонять
        other_ticket = Ticket.objects.create(
            title="Розетка",
            description="Искрит",
            location=self.location,
            category=self.category,
            author=self.applicant,
        )
        self.login("executor1")
        resp = self.client.post(
            reverse("ticket_assign", args=[other_ticket.pk]),
            {"assignee": self.executor.pk, "priority": Ticket.Priority.HIGH},
        )
        self.assertEqual(resp.status_code, 403)
        other_ticket.refresh_from_db()
        self.assertIsNone(other_ticket.assignee)
        self.assertEqual(other_ticket.status, Ticket.Status.NEW)

    def test_applicant_cannot_assign_or_reject(self):
        self.login("student1")
        self.assertEqual(
            self.client.post(
                reverse("ticket_assign", args=[self.ticket.pk]),
                {"assignee": self.executor.pk, "priority": Ticket.Priority.HIGH},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse("ticket_reject", args=[self.ticket.pk]), {"note": "Причина"}).status_code,
            403,
        )

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(reverse("ticket_list"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('ticket_list')}")

    # ---------- 5. Комментарии (обычный и AJAX) ----------

    def test_comment_route_and_ajax(self):
        self.login("student1")
        url = reverse("ticket_comment", args=[self.ticket.pk])

        # Обычный POST
        resp = self.client.post(url, {"text": "Уточнение: корпус 1"})
        self.assertRedirects(resp, reverse("ticket_detail", args=[self.ticket.pk]))
        self.assertEqual(self.ticket.comments.count(), 1)

        # AJAX POST
        ajax_resp = self.client.post(
            url, {"text": "Второе уточнение"}, HTTP_X_REQUESTED_WITH="XMLHttpRequest"
        )
        self.assertEqual(ajax_resp.status_code, 200)
        self.assertTrue(ajax_resp.json()["ok"])
        self.assertIn("Второе уточнение", ajax_resp.json()["html"])

        # Пустой AJAX комментарий -> 400
        bad_resp = self.client.post(url, {"text": "   "}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(bad_resp.status_code, 400)
        self.assertFalse(bad_resp.json()["ok"])

    # ---------- 6. Фото и лимит 3 штук ----------

    def test_photo_limit_max_three(self):
        self.login("student1")
        data_ok = {
            "title": "Три фото",
            "description": "Описание",
            "location": self.location.pk,
            "category": self.category.pk,
            "priority": Ticket.Priority.LOW,
            "photos": [make_test_image("1.png"), make_test_image("2.png"), make_test_image("3.png")],
        }
        resp = self.client.post(reverse("ticket_create"), data_ok)
        created = Ticket.objects.get(title="Три фото")
        self.assertRedirects(resp, reverse("ticket_detail", args=[created.pk]))
        self.assertEqual(created.attachments.count(), 3)

        # Автор может открыть своё фото
        first_att = created.attachments.first()
        self.assertEqual(self.client.get(reverse("attachment_file", args=[first_att.pk])).status_code, 200)

        data_too_many = {
            "title": "Четыре фото",
            "description": "Описание",
            "location": self.location.pk,
            "category": self.category.pk,
            "priority": Ticket.Priority.LOW,
            "photos": [make_test_image(f"f{i}.png") for i in range(4)],
        }
        resp_bad = self.client.post(reverse("ticket_create"), data_too_many)
        self.assertEqual(resp_bad.status_code, 200)
        self.assertIn("photos", resp_bad.context["form"].errors)
        self.assertFalse(Ticket.objects.filter(title="Четыре фото").exists())

    # ---------- 7. Профиль и регистрация ----------

    def test_registration_always_creates_applicant(self):
        self.client.post(
            reverse("register"),
            {
                "username": "newbie",
                "email": "newbie@example.com",
                "password1": "Zq7-mTest-pass",
                "password2": "Zq7-mTest-pass",
                "role": User.Role.DISPATCHER,
            },
        )
        user = User.objects.get(username="newbie")
        self.assertEqual(user.role, User.Role.APPLICANT)

    def test_profile_updates_contacts_not_role(self):
        self.login("student1")
        url = reverse("profile")
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(
            url,
            {
                "first_name": "Айбек",
                "last_name": "Токтогулов",
                "email": "aibek@example.com",
                "role": User.Role.ADMIN,
            },
        )
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.first_name, "Айбек")
        self.assertEqual(self.applicant.email, "aibek@example.com")
        self.assertEqual(self.applicant.role, User.Role.APPLICANT)

    # ---------- 8. Поиск по-русски и по номеру ----------

    def test_russian_case_insensitive_search_and_number_search(self):
        self.login("student1")
        resp = self.client.get(reverse("ticket_list"), {"q": "проектор"})
        self.assertContains(resp, "Проектор")

        for query in (f"#{self.ticket.pk}", f"№{self.ticket.pk}"):
            resp_num = self.client.get(reverse("ticket_list"), {"q": query})
            self.assertContains(resp_num, "Проектор")

    # ---------- 9. Отчёт без решённых заявок ----------

    def test_report_without_resolved_tickets(self):
        self.login("dispatcher1")
        resp = self.client.get(reverse("report"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["open_count"], 1)
        self.assertEqual(resp.context["resolved_count"], 0)
        self.assertIsNone(resp.context["average"])
        self.assertContains(resp, "—")

    # ---------- 10. Админка: status, resolved_at и история read-only ----------

    def test_admin_readonly_fields_and_history_permissions(self):
        request = RequestFactory().get("/admin/")
        request.user = self.admin_user

        ticket_admin = admin.site._registry[Ticket]
        for field in ("status", "priority", "author", "assignee", "resolved_at"):
            self.assertIn(field, ticket_admin.readonly_fields)
        self.assertFalse(ticket_admin.has_add_permission(request))

        attachment_inlines = [
            inline for inline in ticket_admin.inlines if inline.model is Attachment
        ]
        self.assertEqual(len(attachment_inlines), 1)
        self.assertEqual(attachment_inlines[0].max_num, 3)

        attachment_admin = admin.site._registry[Attachment]
        self.assertFalse(attachment_admin.has_add_permission(request))

        history_admin = admin.site._registry[TicketHistory]
        self.assertFalse(history_admin.has_add_permission(request))
        self.assertFalse(history_admin.has_change_permission(request))
        self.assertFalse(history_admin.has_delete_permission(request))

    def test_admin_add_ticket_and_attachment_forbidden_via_http(self):
        self.login("admin1")
        self.assertEqual(self.client.get(reverse("admin:tickets_ticket_add")).status_code, 403)
        self.assertEqual(self.client.get(reverse("admin:tickets_attachment_add")).status_code, 403)

    def test_search_and_filters_ignore_non_decimal_unicode_digits(self):
        self.login("dispatcher1")
        # "²" (\u00b2): isdigit() == True, но isdecimal() == False — раньше падало с ValueError
        for params in (
            {"location": "²"},
            {"category": "²"},
            {"assignee": "²"},
            {"q": "²"},
            {"q": "#²"},
            {"q": "№²"},
        ):
            resp = self.client.get(reverse("ticket_list"), params)
            self.assertEqual(resp.status_code, 200)

        # Обычные десятичные фильтры продолжают работать
        resp_ok = self.client.get(
            reverse("ticket_list"),
            {"location": str(self.location.pk), "category": str(self.category.pk), "q": f"#{self.ticket.pk}"},
        )
        self.assertEqual(resp_ok.status_code, 200)
        self.assertContains(resp_ok, "Проектор")

    # ---------- 11. seed_demo ----------

    def test_seed_demo_skipped_when_debug_false(self):
        users_before = User.objects.count()
        tickets_before = Ticket.objects.count()
        with override_settings(DEBUG=False):
            call_command("seed_demo")
        self.assertEqual(User.objects.count(), users_before)
        self.assertEqual(Ticket.objects.count(), tickets_before)

    def test_seed_demo_idempotent_and_creates_photos(self):
        TicketHistory.objects.all().delete()
        Comment.objects.all().delete()
        Attachment.objects.all().delete()
        Ticket.objects.all().delete()
        with override_settings(DEBUG=True):
            call_command("seed_demo")
            self.assertEqual(Ticket.objects.count(), 25)
            self.assertEqual(Attachment.objects.count(), 3)

            ex = User.objects.get(username="executor2")
            old_hash = ex.password
            ex.set_password("CustomPass999")
            ex.save()
            new_hash = ex.password
            self.assertNotEqual(old_hash, new_hash)

            # Повторный запуск не дублирует заявки/фото и не сбрасывает пароль
            call_command("seed_demo")
            self.assertEqual(Ticket.objects.count(), 25)
            self.assertEqual(Attachment.objects.count(), 3)
            ex.refresh_from_db()
            self.assertEqual(ex.password, new_hash)
