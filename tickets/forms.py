from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import Comment, Ticket, User

MAX_PHOTOS = 3
MAX_PHOTO_SIZE = 5 * 1024 * 1024  # 5 МБ


class RegisterForm(UserCreationForm):
    class Meta:
        model = User
        fields = ("username", "email")


class ProfileForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ("first_name", "last_name", "email")
        labels = {"first_name": "Имя", "last_name": "Фамилия", "email": "Email"}


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput(attrs={"accept": "image/*"}))
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_clean = super().clean
        if isinstance(data, (list, tuple)):
            return [single_clean(item, initial) for item in data]
        return [single_clean(data, initial)] if data else []


class TicketForm(forms.ModelForm):
    photos = MultipleImageField(
        label="Фото (до 3 штук)",
        required=False,
        help_text="До 3 фото, каждое не больше 5 МБ.",
    )

    class Meta:
        model = Ticket
        fields = ("title", "description", "location", "category", "priority")
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    def clean_photos(self):
        photos = self.cleaned_data.get("photos") or []
        if len(photos) > MAX_PHOTOS:
            raise forms.ValidationError(f"Можно прикрепить не больше {MAX_PHOTOS} фото.")
        for photo in photos:
            if photo.size > MAX_PHOTO_SIZE:
                raise forms.ValidationError(f"Файл «{photo.name}» больше 5 МБ.")
        return photos


class CommentForm(forms.ModelForm):
    class Meta:
        model = Comment
        fields = ("text",)
        widgets = {"text": forms.Textarea(attrs={"rows": 3})}


class AssignForm(forms.Form):
    """Диспетчер: выбирает исполнителя и приоритет."""

    assignee = forms.ModelChoiceField(
        label="Исполнитель",
        queryset=User.objects.filter(role=User.Role.EXECUTOR),
        empty_label="— выберите —",
    )
    priority = forms.ChoiceField(label="Приоритет", choices=Ticket.Priority.choices)


class NoteForm(forms.Form):
    """Пояснение к смене статуса: результат, причина отклонения, причина возврата."""

    note = forms.CharField(
        label="Пояснение",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )