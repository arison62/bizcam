# apps/core/middleware.py
"""
Middlewares transverses de l'application Core.

- CorrelationIdMiddleware : trace un flux de bout en bout.
- UserContextMiddleware : positionne `current_user_id` pour tout utilisateur authentifié par session.
"""

import logging
import uuid

from apps.core.context import request_context

logger = logging.getLogger(__name__)

CORRELATION_ID_HEADER = "X-Correlation-Id"


class CorrelationIdMiddleware:
    """
    Garantit qu'un `correlation_id` traverse toute la requête, de l'entrée HTTP
    jusqu'aux messages Outbox déclenchés.
    À placer le plus tôt possible dans MIDDLEWARE.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get(CORRELATION_ID_HEADER)
        try:
            correlation_id = uuid.UUID(incoming) if incoming else uuid.uuid4()
        except ValueError:
            correlation_id = uuid.uuid4()

        request.correlation_id = correlation_id

        with request_context(correlation_id=correlation_id):
            response = self.get_response(request)
            response[CORRELATION_ID_HEADER] = str(correlation_id)
            return response


class UserContextMiddleware:
    """
    Positionne `current_user_id` pour les requêtes authentifiées par SESSION Django.
    À placer APRÈS `django.contrib.auth.middleware.AuthenticationMiddleware`.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            with request_context(user_id=user.id):
                return self.get_response(request)
        return self.get_response(request)