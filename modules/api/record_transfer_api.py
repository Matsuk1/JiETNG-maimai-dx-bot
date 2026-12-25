import logging

from flask import Blueprint, current_app, jsonify, request

from modules.api.api_auth import (
    api_error_boundary,
    maimai_session_cors,
    require_import_token,
)
from modules.event_tracker import track_event
from modules.import_manager import ImportValidationError, import_processed_payload
from modules.task_runtime import check_rate_limit

logger = logging.getLogger(__name__)
record_transfer_api = Blueprint("record_transfer_api", __name__)


@record_transfer_api.route("/api/v2/import/records", methods=["POST", "OPTIONS"])
@require_import_token
@api_error_boundary(cors=True)
def import_records():
    if request.method == "OPTIONS":
        return maimai_session_cors(current_app.make_response(("", 204)))

    token = request.import_token_info
    user_id = token["user_id"]
    if check_rate_limit(user_id, "api_import_records"):
        return maimai_session_cors(
            jsonify(
                {
                    "error": "Rate limited",
                    "message": "Too many import requests. Please retry later.",
                }
            )
        ), 429

    try:
        result = import_processed_payload(
            user_id,
            request.get_json(force=True, silent=False),
            source=f"import_token:{token.get('token_id')}",
            revision=token["game_revision"],
        )
        logger.info(
            "[API] Import records: user_id=%s, token_id=%s, best=%s, recent=%s",
            user_id,
            token.get("token_id"),
            result["best_count"],
            result["recent_count"],
        )
        track_event(
            "record_import",
            user_id=user_id,
            metadata={
                "token_id": token.get("token_id"),
                "best_count": result["best_count"],
                "recent_count": result["recent_count"],
                "version": result["version"],
            },
        )
        return maimai_session_cors(
            jsonify(
                {
                    "success": True,
                    "user_id": user_id,
                    "best_count": result["best_count"],
                    "recent_count": result["recent_count"],
                    "version": result["version"],
                    "message": "Records imported successfully.",
                }
            )
        )
    except ImportValidationError as exc:
        return maimai_session_cors(jsonify({"error": "Invalid payload", "message": str(exc)})), 400
