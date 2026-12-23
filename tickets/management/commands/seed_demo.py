from django.core.management.base import BaseCommand

from tickets.models import Category, Location, Ticket, TicketHistory, User

PASSWORD = "demo12345"

LOCATIONS = [
    ("Корпус 1", "101"), ("Корпус 1", "102"), ("Корпус 1", "205"),
    ("Корпус 2", "12"), ("Корпус 2", "24"), ("Корпус 2", "31"),
]
CATEGORIES = ["Компьютеры", "Проекторы и экраны", "Электрика", "Мебель и прочее"]
USERS = [
    ("dispatcher1", User.Role.DISPATCHER),
    ("executor1", User.Role.EXECUTOR),
    ("executor2", User.Role.EXECUTOR),
    ("executor3", User.Role.EXECUTOR),
    ("student1", User.Role.APPLICANT),
    ("student2", User.Role.APPLICANT),
]
TITLES = [
    "Не включается проектор", "Не работает розетка", "Компьютер не загружается",
    "Сломан стул", "Нет интернета на ПК", "Мигает лампа", "Не работает мышь",
    "Проектор показывает без цвета",
]


class Command(BaseCommand):
    help = "Создаёт демо-данные: кабинеты, категории, аккаунты и 25 заявок"

    def handle(self, *args, **options):
        locations = [Location.objects.get_or_create(building=b, room=r)[0] for b, r in LOCATIONS]
        categories = [Category.objects.get_or_create(name=n)[0] for n in CATEGORIES]

        users = {}
        for username, role in USERS:
            user, created = User.objects.get_or_create(username=username, defaults={"role": role})
            if created:
                user.set_password(PASSWORD)
                user.save()
            users[username] = user

        if Ticket.objects.exists():
            self.stdout.write("Заявки уже есть, пропускаю их создание.")
        else:
            self.create_tickets(users, locations, categories)

        self.stdout.write(self.style.SUCCESS(f"Готово. Пароль всех демо-аккаунтов: {PASSWORD}"))

    def create_tickets(self, users, locations, categories):
        dispatcher = users["dispatcher1"]
        executors = [users["executor1"], users["executor2"], users["executor3"]]
        authors = [users["student1"], users["student2"]]
        priorities = [Ticket.Priority.LOW, Ticket.Priority.MEDIUM, Ticket.Priority.HIGH]
        S = Ticket.Status

        for i in range(25):
            author = authors[i % 2]
            executor = executors[i % 3]
            ticket = Ticket.objects.create(
                title=TITLES[i % len(TITLES)],
                description="Демо-заявка: подробности проблемы.",
                location=locations[i % len(locations)],
                category=categories[i % len(categories)],
                priority=priorities[i % 3],
                author=author,
            )
            TicketHistory.objects.create(
                ticket=ticket, actor=author, old_status="", new_status=S.NEW, note="Заявка создана"
            )

            stage = i % 6  # 0 новая, 1 назначена, 2 в работе, 3 решена, 4 закрыта, 5 отклонена
            if stage == 5:
                ticket.change_status(S.REJECTED, dispatcher, "Не относится к нашей службе")
                continue
            if stage >= 1:
                ticket.assignee = executor
                ticket.change_status(S.ASSIGNED, dispatcher, f"Назначен исполнитель: {executor.username}")
            if stage >= 2:
                ticket.change_status(S.IN_PROGRESS, executor, "Взята в работу")
            if stage >= 3:
                ticket.change_status(S.RESOLVED, executor, "Неисправность устранена")
            if stage >= 4:
                ticket.change_status(S.CLOSED, author, "Решение подтверждено")