from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils import timezone


class User(AbstractUser):
    class Role(models.TextChoices):
        APPLICANT = "applicant", "Заявитель"
        DISPATCHER = "dispatcher", "Диспетчер"
        EXECUTOR = "executor", "Исполнитель"
        ADMIN = "admin", "Администратор"

    role = models.CharField("Роль", max_length=12, choices=Role.choices, default=Role.APPLICANT)

    def save(self, *args, **kwargs):
        if self.is_superuser:
            self.role = self.Role.ADMIN
        super().save(*args, **kwargs)


class Location(models.Model):
    building = models.CharField("Корпус", max_length=50)
    room = models.CharField("Кабинет", max_length=50)

    class Meta:
        ordering = ["building", "room"]
        constraints = [
            models.UniqueConstraint(fields=["building", "room"], name="unique_building_room"),
        ]

    def __str__(self):
        return f"{self.building}, каб. {self.room}"


class Category(models.Model):
    name = models.CharField("Название", max_length=100, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Ticket(models.Model):
    class Status(models.TextChoices):
        NEW = "new", "Новая"
        ASSIGNED = "assigned", "Назначена"
        IN_PROGRESS = "in_progress", "В работе"
        RESOLVED = "resolved", "Решена"
        CLOSED = "closed", "Закрыта"
        REJECTED = "rejected", "Отклонена"

    class Priority(models.TextChoices):
        LOW = "low", "Низкий"
        MEDIUM = "medium", "Средний"
        HIGH = "high", "Высокий"

    ALLOWED_TRANSITIONS = {
        "new": ["assigned", "rejected"],
        "assigned": ["in_progress", "rejected"],
        "in_progress": ["resolved"],
        "resolved": ["closed", "in_progress"],
        "closed": [],
        "rejected": [],
    }
    # для этих переходов обязателен комментарий (результат, причина, объяснение)
    NOTE_REQUIRED = {"resolved", "rejected"}

    title = models.CharField("Тема", max_length=200)
    description = models.TextField("Описание")
    search_text = models.TextField(blank=True, editable=False)
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="tickets", verbose_name="Кабинет")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="tickets", verbose_name="Категория")
    priority = models.CharField("Приоритет", max_length=10, choices=Priority.choices, default=Priority.MEDIUM)
    status = models.CharField("Статус", max_length=15, choices=Status.choices, default=Status.NEW)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="tickets")
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="assigned_tickets"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status"]),
            models.Index(fields=["priority"]),
            models.Index(fields=["created_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(status__in=["resolved", "closed"]) | models.Q(resolved_at__isnull=True),
                name="resolved_at_only_when_resolved",
            ),
        ]

    def save(self, *args, **kwargs):
        self.search_text = f"{self.title} {self.description}".casefold()
        super().save(*args, **kwargs)

    def can_change_status_to(self, new_status):
        return new_status in self.ALLOWED_TRANSITIONS.get(self.status, [])

    def change_status(self, new_status, actor, note="", extra_updates=None):
        """Единственное место, где меняется статус: атомарно, проверка, resolved_at и история."""
        if not self.can_change_status_to(new_status):
            raise ValidationError("Такой переход статуса не разрешён.")
        note = note.strip()
        reopening = self.status == self.Status.RESOLVED and new_status == self.Status.IN_PROGRESS
        if (new_status in self.NOTE_REQUIRED or reopening) and not note:
            raise ValidationError("Нужно написать пояснение.")

        with transaction.atomic():
            old_status = self.status
            updates = {"status": new_status, "updated_at": timezone.now()}
            if new_status == self.Status.RESOLVED:
                updates["resolved_at"] = timezone.now()
            elif reopening:
                updates["resolved_at"] = None
            if extra_updates:
                updates.update(extra_updates)

            updated = Ticket.objects.filter(pk=self.pk, status=old_status).update(**updates)
            if not updated:
                raise ValidationError("Статус заявки уже изменён. Обновите страницу.")

            for field, value in updates.items():
                setattr(self, field, value)
            TicketHistory.objects.create(
                ticket=self, actor=actor, old_status=old_status, new_status=new_status, note=note
            )

    def __str__(self):
        return f"#{self.pk} {self.title}"


class Attachment(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="attachments")
    file = models.ImageField("Фото", upload_to="tickets/%Y/%m/")
    created_at = models.DateTimeField(auto_now_add=True)


class Comment(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    text = models.TextField("Комментарий")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class TicketHistory(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.PROTECT, related_name="history")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    old_status = models.CharField(max_length=15, choices=Ticket.Status.choices, blank=True)
    new_status = models.CharField(max_length=15, choices=Ticket.Status.choices)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]