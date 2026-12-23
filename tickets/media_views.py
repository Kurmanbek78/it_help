from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404

from .models import Attachment
from .views import get_ticket_or_403


@login_required
def attachment_file(request, pk):
    attachment = get_object_or_404(Attachment, pk=pk)
    get_ticket_or_403(request.user, attachment.ticket_id)  # чужая заявка даёт 403
    try:
        return FileResponse(attachment.file.open("rb"))
    except FileNotFoundError:
        raise Http404