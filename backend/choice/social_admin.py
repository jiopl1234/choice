"""Schema and public policy checks for the two implemented administrator steps."""

from typing import Any

from choice.social_types import (
    OpenResourceDiscussionStep,
    PublishInvitationStep,
    SocialAdminView,
    SocialStep,
)

SOCIAL_INSTRUCTIONS = (
    "社会能力只创造机会，不代表人物选择。publish_invitation由有权限的供给点向已有设施送公告，"
    "audience_ids只选本事件真实人物，profile_id只选已有活动配置；"
    "open_resource_discussion只开启已有资源权限的议题，不输出NPC提案、选票、批准或新制度。"
    "不得代人物接受、拒绝、承诺、改变心理，不得直接写关系、怀疑、M或结局。"
    "能力不足时用中文解释并给出已有公告或配送能力内的替代。"
)


def step_definitions() -> dict[str, Any]:
    def identity() -> dict[str, Any]:
        return {"type": "string", "minLength": 1, "maxLength": 128}

    invitation = {
        "kind": {"type": "string", "enum": ["publish_invitation"]},
        "source_id": identity(),
        "facility_id": identity(),
        "audience_ids": {"type": "array", "items": identity(), "minItems": 1, "maxItems": 20},
        "title": {"type": "string", "minLength": 1, "maxLength": 100},
        "topic": {"type": "string", "minLength": 1, "maxLength": 400},
        "profile_id": identity(),
    }
    discussion = {
        "kind": {"type": "string", "enum": ["open_resource_discussion"]},
        "source_id": identity(),
        "resource_id": identity(),
        "topic": {"type": "string", "minLength": 1, "maxLength": 400},
        "governance_version": identity(),
    }
    return {
        name: {
            "type": "object",
            "properties": props,
            "required": list(props),
            "additionalProperties": False,
        }
        for name, props in (
            ("publish_invitation", invitation),
            ("open_resource_discussion", discussion),
        )
    }


def validate_step(step: SocialStep, view: SocialAdminView | None) -> str | None:
    if view is None:
        return "此事件没有启用公开邀约与资源协商能力。"
    facility_id = step.facility_id if isinstance(step, PublishInvitationStep) else step.resource_id
    permission = next(
        (item for item in view.policy.notices if item.source_id == step.source_id), None
    )
    if permission is None or facility_id not in permission.facility_ids:
        return "公告必须来自有权限的真实供给点，并送到允许的已有设施。"
    if isinstance(step, PublishInvitationStep):
        profile = next(
            (item for item in view.policy.meeting_profiles if item.id == step.profile_id), None
        )
        if profile is None or facility_id not in profile.facility_ids:
            return "该地点没有这个已实现的活动配置。"
        if len(step.audience_ids) != len(set(step.audience_ids)) or not set(
            step.audience_ids
        ) <= set(view.npc_ids):
            return "邀请听众必须唯一且属于本事件，不能跨事件组织。"
    elif isinstance(step, OpenResourceDiscussionStep):
        policy = next(
            (item for item in view.policy.governance if item.resource_id == facility_id), None
        )
        if policy is None or policy.version != step.governance_version:
            return "该资源没有这项既有协商权限，不能直接修改制度。"
    return None
