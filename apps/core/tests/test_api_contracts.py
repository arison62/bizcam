import json
from datetime import datetime, timezone
from uuid import uuid4

from django.test import RequestFactory, SimpleTestCase
from pydantic import BaseModel

from apps.core.api.api import handle_business_error
from apps.core.api.responses import accepted, created, paginated
from apps.core.dtos import BaseDTO, PaginatedResult
from apps.core.exceptions import ValidationError
from apps.iam.api.schemas.auth import SessionOut
from apps.iam.api.schemas.organization import OrganizationOut, OrganizationSettings
from apps.iam.api.schemas.user import UserDetailOut
from apps.iam.dto.auth import LoginResultDTO, SessionDTO, UserDTO as AuthUserDTO
from apps.iam.dto.organization import OrganizationSettingsDTO


class ItemDTO(BaseDTO):
    id: int


class ItemOut(BaseModel):
    id: int
    selected: bool = False


class APIContractTests(SimpleTestCase):
    def test_auth_dtos_inherit_core_base_dto(self):
        for dto_class in (AuthUserDTO, SessionDTO, LoginResultDTO):
            with self.subTest(dto=dto_class.__name__):
                self.assertTrue(issubclass(dto_class, BaseDTO))

    def test_created_and_accepted_helpers_return_matching_http_statuses(self):
        created_status, created_response = created({"id": 1})
        accepted_status, accepted_response = accepted()

        self.assertEqual((created_status, created_response.status_code), (201, 201))
        self.assertEqual((accepted_status, accepted_response.status_code), (202, 202))

    def test_business_validation_errors_use_unprocessable_entity_status(self):
        self.assertEqual(ValidationError.http_status, 422)

    def test_business_error_expands_list_details_into_field_errors(self):
        response = handle_business_error(
            RequestFactory().post("/"),
            ValidationError(
                "Valeurs incorrectes.",
                details={"current_password": ["Premier message.", "Second message."]},
            ),
        )

        payload = json.loads(response.content)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            payload["error"]["details"],
            [
                {"field": "current_password", "issue": "Premier message."},
                {"field": "current_password", "issue": "Second message."},
            ],
        )

    def test_paginated_response_applies_item_transform_before_validation(self):
        result = PaginatedResult[ItemDTO](
            items=[ItemDTO(id=1), ItemDTO(id=2)],
            total=2,
            page=1,
            per_page=20,
            pages=1,
        )

        response = paginated(
            result,
            ItemOut,
            transform=lambda item: {
                **item.model_dump(),
                "selected": item.id == 2,
            },
        )

        self.assertEqual([item.selected for item in response.data], [False, True])

    def test_organization_settings_preserve_unknown_settings(self):
        settings = OrganizationSettings.model_validate({"custom_setting": "enabled"})
        settings_dto = OrganizationSettingsDTO.model_validate(
            {"custom_setting": "enabled"}
        )

        self.assertEqual(settings.model_dump()["custom_setting"], "enabled")
        self.assertEqual(settings_dto.model_dump()["custom_setting"], "enabled")

    def test_organization_exposes_effective_active_status(self):
        now = datetime.now(timezone.utc)
        organization = OrganizationOut.model_validate(
            {
                "id": uuid4(),
                "root_id": uuid4(),
                "kind": "ROOT",
                "name": "Tenant",
                "currency": "XAF",
                "timezone": "Africa/Douala",
                "settings": {},
                "status": "ACTIVE",
                "is_active": False,
                "created_at": now,
                "updated_at": now,
            }
        )

        self.assertFalse(organization.is_effectively_active)

    def test_auth_output_schemas_include_compatibility_fields(self):
        now = datetime.now(timezone.utc)
        session = SessionOut.model_validate(
            {
                "id": uuid4(),
                "created_at": now,
                "last_activity_at": now,
                "expires_at": now,
            }
        )
        user = UserDetailOut.model_validate(
            {
                "id": uuid4(),
                "is_active": True,
                "created_at": now,
                "updated_at": now,
            }
        )

        self.assertFalse(session.is_current)
        self.assertFalse(user.must_change_password)
