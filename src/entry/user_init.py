"""Cognito PostConfirmation 트리거: 가입 확인 직후 게임 사용자 항목을 만든다."""

import logging

from entry.users import ensure_user

log = logging.getLogger(__name__)


def lambda_handler(event, context):
    if event.get("triggerSource") == "PostConfirmation_ConfirmSignUp":
        attributes = (event.get("request") or {}).get("userAttributes") or {}
        sub = attributes.get("sub")
        if sub:
            name = attributes.get("preferred_username") or ""
            try:
                ensure_user(sub, name)
            except Exception:  # noqa: BLE001 - 가입 자체는 막지 않는다. $connect 에서 다시 시도한다
                log.exception("ensure_user failed")
    return event
