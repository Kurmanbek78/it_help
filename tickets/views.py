from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_POST

from .forms import AssignForm, CommentForm, NoteForm, ProfileForm, RegisterForm, TicketForm
from .models import Attachment, Category, Location, Ticket, TicketHistory, User

Role = User.Role
Status = Ticket.Status


# ---------- права и доступ ----------

def visible_tickets(user):
    """Какие заявки пользователь вообще может видеть (проверка на сервере)."""
    qs = Ticket.objects.select_related("author", "assignee", "location", "category")
    if user.role in (Role.DISPATCHER, Role.ADMIN):
        return qs
    if user.role == Role.EXECUTOR:
        return qs.filter(assignee=user)
    return qs.filter(author=user)


def get_ticket_or_403(user, pk):
    ticket = get_object_or_404(Ticket.objects.select_related("author", "assignee", "location", "category"), pk=pk)
    if not visible_tickets(user).filter(pk=pk).exists():
        raise PermissionDenied
    return ticket


def is_assigned_executor(user, ticket):
    return user.role == Role.EXECUTOR and ticket.assignee_id == user.id


def do_transition(request, ticket, new_status, note="", ok_message="Статус обновлён.", extra_updates=None):
    try:
        ticket.change_status(new_status, request.user, note, extra_updates=extra_updates)
    except ValidationError as e:
        messages.error(request, e.messages[0])
        return False
    messages.success(request, ok_message)
    return True


def unavailable(request, ticket):
    messages.error(request, "Это действие сейчас недоступно для заявки.")
    return redirect("ticket_detail", pk=ticket.pk)


# ---------- общие страницы ----------

def home(request):
    return render(request, "home.html")


def register(request):
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()  # роль по умолчанию: заявитель
            login(request, user)
            return redirect("home")
    else:
        form = RegisterForm()
    return render(request, "registration/register.html", {"form": form})


@login_required
def profile(request):
    user = request.user
    if request.method == "POST":
        form = ProfileForm(request.POST, instance=user)
        if form.is_valid():
            form.save()
            messages.success(request, "Профиль обновлён.")
            return redirect("profile")
    else:
        form = ProfileForm(instance=user)

    if user.role == Role.APPLICANT:
        tickets_label = "Создано заявок"
    elif user.role == Role.EXECUTOR:
        tickets_label = "Назначено задач"
    else:
        tickets_label = "Всего заявок в системе"

    context = {
        "form": form,
        "tickets_label": tickets_label,
        "tickets_count": visible_tickets(user).count(),
    }
    return render(request, "tickets/profile.html", context)


# ---------- заявки ----------

@login_required
def ticket_list(request):
    tickets = visible_tickets(request.user)
    get = request.GET

    status = get.get("status", "")
    priority = get.get("priority", "")
    q = get.get("q", "").strip()
    location = get.get("location", "")
    category = get.get("category", "")
    assignee = get.get("assignee", "")

    if status in Status.values:
        tickets = tickets.filter(status=status)
    if priority in Ticket.Priority.values:
        tickets = tickets.filter(priority=priority)
    if location.isdecimal():
        tickets = tickets.filter(location_id=location)
    if category.isdecimal():
        tickets = tickets.filter(category_id=category)
    if assignee.isdecimal():
        tickets = tickets.filter(assignee_id=assignee)
    if q:
        condition = Q(search_text__contains=q.casefold())
        num = q.lstrip("#№").strip()
        if num.isdecimal():
            condition |= Q(pk=int(num))
        tickets = tickets.filter(condition)

    page = Paginator(tickets, 10).get_page(get.get("page"))
    context = {
        "page": page,
        "q": q,
        "status": status,
        "priority": priority,
        "location": location,
        "category": category,
        "assignee": assignee,
        "statuses": Status.choices,
        "priorities": Ticket.Priority.choices,
        "locations": Location.objects.all(),
        "categories": Category.objects.all(),
        "executors": User.objects.filter(role=Role.EXECUTOR),
    }
    return render(request, "tickets/ticket_list.html", context)


@login_required
def ticket_create(request):
    if request.method == "POST":
        form = TicketForm(request.POST, request.FILES)
        if form.is_valid():
            with transaction.atomic():
                ticket = form.save(commit=False)
                ticket.author = request.user
                ticket.save()
                for photo in form.cleaned_data["photos"]:
                    Attachment.objects.create(ticket=ticket, file=photo)
                TicketHistory.objects.create(
                    ticket=ticket, actor=request.user, old_status="", new_status=Status.NEW, note="Заявка создана"
                )
            messages.success(request, f"Заявка №{ticket.pk} создана.")
            return redirect("ticket_detail", pk=ticket.pk)
    else:
        form = TicketForm()
    return render(request, "tickets/ticket_form.html", {"form": form})


@login_required
def ticket_detail(request, pk):
    ticket = get_ticket_or_403(request.user, pk)
    user = request.user
    is_author = ticket.author_id == user.id
    is_dispatcher = user.role == Role.DISPATCHER
    executor_here = is_assigned_executor(user, ticket)

    context = {
        "ticket": ticket,
        "form": CommentForm(),
        "assign_form": AssignForm(initial={"priority": ticket.priority}),
        "note_form": NoteForm(),
        "attachments": ticket.attachments.all(),
        "comments": ticket.comments.select_related("author"),
        "history": ticket.history.select_related("actor"),
        "can_assign": is_dispatcher and ticket.status == Status.NEW,
        "can_reject": is_dispatcher and ticket.status in (Status.NEW, Status.ASSIGNED),
        "can_start": executor_here and ticket.status == Status.ASSIGNED,
        "can_resolve": executor_here and ticket.status == Status.IN_PROGRESS,
        "can_confirm": is_author and ticket.status == Status.RESOLVED,
        "can_reopen": is_author and ticket.status == Status.RESOLVED,
    }
    return render(request, "tickets/ticket_detail.html", context)


@login_required
@require_POST
def ticket_comment(request, pk):
    ticket = get_ticket_or_403(request.user, pk)
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    form = CommentForm(request.POST)
    if form.is_valid():
        comment = form.save(commit=False)
        comment.ticket = ticket
        comment.author = request.user
        comment.save()
        if is_ajax:
            html = render_to_string("tickets/_comment.html", {"c": comment}, request=request)
            return JsonResponse({"ok": True, "html": html})
        return redirect("ticket_detail", pk=ticket.pk)

    error = form.errors["text"][0] if "text" in form.errors else "Проверьте текст комментария."
    if is_ajax:
        return JsonResponse({"ok": False, "error": error}, status=400)
    messages.error(request, error)
    return redirect("ticket_detail", pk=ticket.pk)


# ---------- действия над заявкой (только POST) ----------

@login_required
@require_POST
def ticket_assign(request, pk):
    ticket = get_ticket_or_403(request.user, pk)
    if request.user.role != Role.DISPATCHER:
        raise PermissionDenied
    if ticket.status != Status.NEW:
        return unavailable(request, ticket)
    form = AssignForm(request.POST)
    if form.is_valid():
        assignee = form.cleaned_data["assignee"]
        do_transition(
            request,
            ticket,
            Status.ASSIGNED,
            f"Назначен исполнитель: {assignee.username}",
            "Исполнитель назначен.",
            extra_updates={"assignee": assignee, "priority": form.cleaned_data["priority"]},
        )
    else:
        messages.error(request, "Выберите исполнителя и приоритет.")
    return redirect("ticket_detail", pk=ticket.pk)


@login_required
@require_POST
def ticket_reject(request, pk):
    ticket = get_ticket_or_403(request.user, pk)
    if request.user.role != Role.DISPATCHER:
        raise PermissionDenied
    if ticket.status not in (Status.NEW, Status.ASSIGNED):
        return unavailable(request, ticket)
    do_transition(request, ticket, Status.REJECTED, request.POST.get("note", ""), "Заявка отклонена.")
    return redirect("ticket_detail", pk=ticket.pk)


@login_required
@require_POST
def ticket_start(request, pk):
    ticket = get_ticket_or_403(request.user, pk)
    if not is_assigned_executor(request.user, ticket):
        raise PermissionDenied
    if ticket.status != Status.ASSIGNED:
        return unavailable(request, ticket)
    do_transition(request, ticket, Status.IN_PROGRESS, "Взята в работу", "Заявка взята в работу.")
    return redirect("ticket_detail", pk=ticket.pk)


@login_required
@require_POST
def ticket_resolve(request, pk):
    ticket = get_ticket_or_403(request.user, pk)
    if not is_assigned_executor(request.user, ticket):
        raise PermissionDenied
    if ticket.status != Status.IN_PROGRESS:
        return unavailable(request, ticket)
    do_transition(request, ticket, Status.RESOLVED, request.POST.get("note", ""), "Заявка отмечена решённой.")
    return redirect("ticket_detail", pk=ticket.pk)


@login_required
@require_POST
def ticket_confirm(request, pk):
    ticket = get_ticket_or_403(request.user, pk)
    if ticket.author_id != request.user.id:
        raise PermissionDenied
    if ticket.status != Status.RESOLVED:
        return unavailable(request, ticket)
    do_transition(request, ticket, Status.CLOSED, "Решение подтверждено", "Заявка закрыта.")
    return redirect("ticket_detail", pk=ticket.pk)


@login_required
@require_POST
def ticket_reopen(request, pk):
    ticket = get_ticket_or_403(request.user, pk)
    if ticket.author_id != request.user.id:
        raise PermissionDenied
    if ticket.status != Status.RESOLVED:
        return unavailable(request, ticket)
    do_transition(request, ticket, Status.IN_PROGRESS, request.POST.get("note", ""), "Заявка возвращена в работу.")
    return redirect("ticket_detail", pk=ticket.pk)


# ---------- отчёт ----------

@login_required
def report(request):
    if request.user.role not in (Role.DISPATCHER, Role.ADMIN):
        raise PermissionDenied

    open_count = Ticket.objects.filter(status__in=[Status.NEW, Status.ASSIGNED, Status.IN_PROGRESS]).count()
    resolved = Ticket.objects.filter(resolved_at__isnull=False)  # время последнего решения
    resolved_count = resolved.count()

    durations = [r - c for c, r in resolved.values_list("created_at", "resolved_at")]
    average = sum(durations, timedelta()) / len(durations) if durations else None  # без деления на ноль

    context = {"open_count": open_count, "resolved_count": resolved_count, "average": average}
    return render(request, "tickets/report.html", context)