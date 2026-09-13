"""
apps/core/middleware.py — Middlewares transverses.

Deux middlewares actifs dès aujourd'hui :

- `CorrelationIdMiddleware` : trace un flux de bout en bout.
- `UserContextMiddleware` : positionne `current_user_id` pour tout
  utilisateur authentifié par SESSION (cookie, cas Inertia). Pour le cas
  JWT (Bearer, cas mobile/API), c'est `apps.core.api.deps.JWTAuth` qui
  positionne ce même ContextVar au moment de l'authentification — les deux
  chemins convergent vers `apps.core.context.set_current_user_id`, jamais
  dupliqués.

`OrganizationContextMiddleware` (RLS, ANNEXE G.1) n'est volontairement PAS
ici, ni codée ailleurs pour l'instant : voir la note en bas de fichier.
"""

import uuid

from apps.core.context import request_context

CORRELATION_ID_HEADER = "X-Correlation-Id"


class CorrelationIdMiddleware:
    """Garantit qu'un `correlation_id` traverse toute la requête, de
    l'entrée HTTP jusqu'aux messages Outbox qu'elle déclenche.

    Réutilise l'id fourni par un client ou un proxy amont si présent et
    valide — utile pour tracer un flux qui traverse plusieurs services.

    Doit être placé tôt dans `MIDDLEWARE` (avant tout middleware métier qui
    pourrait émettre un événement), pour que `get_current_correlation_id()`
    retourne toujours un id cohérent pour toute la durée de la requête.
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
    """Positionne `current_user_id` pour toute requête authentifiée par
    SESSION Django (cookie) — endpoints Ninja appelés depuis une page
    Inertia déjà connectée, ou Inertia lui-même.

    DOIT être placé APRÈS `django.contrib.auth.middleware.AuthenticationMiddleware`
    dans `MIDDLEWARE` (c'est lui qui peuple `request.user`).

    Ce middleware s'imbrique naturellement dans le `request_context()` du
    `CorrelationIdMiddleware` : il ne touche qu'à `user_id`, laissant
    `correlation_id` intact grâce au mécanisme UNSET.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            with request_context(user_id=user.id):
                return self.get_response(request)
        return self.get_response(request)


# -------------------------------------------------------------------------
# Note de conception — OrganizationContextMiddleware (RLS, ANNEXE G.1)
# -------------------------------------------------------------------------
#
# PAS câblée ici, intentionnellement : résoudre l'organisation active
# suppose `apps.iam.models.Membership` (ANNEXE E #2), qui n'existe pas
# encore. Écrire dès maintenant un import (même différé/local) vers un
# modèle qui n'existe pas créerait un piège différé : le code ne casserait
# RIEN au démarrage (l'import ne s'exécute qu'à l'appel), mais lèverait une
# ImportError sur la toute première requête authentifiée — y compris sur
# /admin/, avant même qu'IAM existe.
#
# Algorithme prévu, à implémenter dans `apps/iam/middleware.py` (même app
# que Membership — cohérent avec la règle "apps.core ne dépend jamais d'un
# domaine métier au chargement", déjà appliquée à l'EventBus) dès que
# `apps.iam.models.Membership` existe :
#
#   1. Si `request.session["active_organization_id"]` est déjà positionné
#      (l'utilisateur a explicitement choisi une organisation active dans
#      une session précédente), l'utiliser tel quel.
#   2. Sinon, résoudre le premier Membership ACTIF de l'utilisateur
#      (`Membership.objects.filter(user=user, status=ACTIVE).select_related(
#      "organization").first()`), le mémoriser en session, et positionner
#      `current_branch_ids` à partir de ses branches autorisées.
#   3. Appeler `apps.core.context.set_current_organization_id(org_id)` —
#      jamais construire l'appel SQL `SET LOCAL app.organization_id` ici :
#      ça reste la responsabilité du routeur de connexion DB
#      (ANNEXE G.1), pas d'un middleware Django.
#
# Ce fichier garde le contrat (`set_current_organization_id`,
# `set_current_branch_ids` déjà posés dans apps/core/context.py) prêt à
# être consommé — seul le point d'entrée HTTP manque.