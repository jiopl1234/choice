"""Pure social proposals; the authority owns facts, clock, and every commit."""

from collections.abc import Sequence
from math import ceil, hypot
from typing import TYPE_CHECKING, Any, Literal, Protocol
from uuid import uuid4

from choice.social_types import (
    BoardEntry,
    CommitmentState,
    CourierProgress,
    CourierRequest,
    InvitationResponse,
    InvitationState,
    NoticeState,
    OccupancyPatch,
    OpenResourceDiscussionStep,
    PhysicalIntentPatch,
    PublishInvitationStep,
    ResourceDiscussionState,
    ResourceRuleState,
    RuleBallot,
    RuleProposalState,
    SeatClaim,
    SeatPurpose,
    SocialAction,
    SocialChoiceView,
    SocialDelta,
    SocialPolicy,
    SocialStep,
)
from choice.values import FactProposal, ValueModel

if TYPE_CHECKING:
    from choice.admin import AdminPlan
    from choice.models import EventState, Prop, SupplySource


def updated[V: ValueModel](value: V, **changes: Any) -> V:
    return type(value).model_validate({**value.model_dump(), **changes})


class CourierPort(Protocol):
    def preflight(self, event: "EventState", source_id: str, destination_id: str) -> None: ...
    def progress(self, event: "EventState", notice: NoticeState) -> CourierProgress: ...


def new_id(event: "EventState") -> str:
    return f"{event.event_id}:{uuid4().hex}"


def traffic_enabled(event: "EventState") -> bool:
    traffic = getattr(event, "traffic", None)
    return (traffic is not None and getattr(traffic, "definition", None) is not None) or any(
        item.get("name") == "traffic"
        for item in event.content_config.get("modules", [])
        if isinstance(item, dict)
    )


def known(event: "EventState", npc_id: str, fact_id: str | None) -> bool:
    if fact_id is None:
        return False
    npc = next(item for item in event.npcs if item.id == npc_id)
    facts = {item.id: item for item in event.facts}
    pending = list(npc.known_fact_ids)
    visited: set[str] = set()
    while pending:
        identity = pending.pop()
        if identity == fact_id:
            return True
        if identity in visited:
            continue
        visited.add(identity)
        fact = facts.get(identity)
        if fact is not None:
            pending.extend(fact.evidence_ids)
            if fact.kind == "social_read":
                pending.append(fact.source)
    return False


def proposal(
    event: "EventState",
    *,
    kind: str,
    text: str,
    source: str,
    x: float,
    y: float,
    actor_ids: list[str] | None = None,
    evidence_ids: list[str] | None = None,
    listener_ids: list[str] | None = None,
    public: bool = True,
    at_ms: int | None = None,
) -> FactProposal:
    return FactProposal(
        id=new_id(event),
        kind=kind,
        text=text,
        source=source,
        actor_ids=actor_ids or [],
        x=x,
        y=y,
        listener_ids=listener_ids,
        public=public,
        evidence_ids=list(dict.fromkeys(evidence_ids or [])),
        time_ms=event.simulation_time_ms if at_ms is None else at_ms,
    )


class SocialSystem:
    def __init__(self, policy: SocialPolicy, *, courier: CourierPort | None = None) -> None:
        self.policy = policy
        self.courier = courier

    def validate_policy(self, event: "EventState") -> None:
        props = {item.id for item in event.props}
        sources = {item.id for item in event.supply_sources}
        npcs = {item.id for item in event.npcs}
        for permission in self.policy.notices:
            if permission.source_id not in sources or not set(permission.facility_ids) <= props:
                raise ValueError("公告权限必须引用已有供给点与设施。")
        for profile in self.policy.meeting_profiles:
            if not set(profile.facility_ids) <= props:
                raise ValueError("邀约活动必须引用已有设施。")
        for governance in self.policy.governance:
            parties = {
                governance.owner_id,
                *governance.proposer_ids,
                *governance.voter_ids,
                *governance.user_ids,
            }
            if governance.resource_id not in props or not parties <= npcs:
                raise ValueError("资源规则必须引用本事件的设施与真实人物。")

    def initialize(self, event: "EventState") -> SocialDelta | None:
        state = event.social
        if state.initialized:
            return None
        self.validate_policy(event)
        facts: list[FactProposal] = []
        boards = list(state.boards)
        names = {item.id: item.name for item in event.npcs}
        for governance in self.policy.governance:
            prop = next(item for item in event.props if item.id == governance.resource_id)
            fact = proposal(
                event,
                kind="resource_governance",
                source=prop.id,
                x=prop.x,
                y=prop.y,
                text=f"{prop.name}的既有公告：规则需相关人物真实提议与表决，由{names[governance.owner_id]}实际授权；未回应不算同意。",
            )
            facts.append(fact)
            boards.append(BoardEntry(fact_id=fact.id, location_id=prop.id))
        return SocialDelta(
            state=updated(state, policy=self.policy, initialized=True, boards=boards), facts=facts
        )

    def preflight(self, event: "EventState", steps: Sequence[Any]) -> None:
        self.validate_policy(event)
        if event.outcome == "failure" or event.simulation_mode == "stopped":
            raise ValueError("此事件已经停止，不能创造新的社会机会。")
        sources = {item.id: item for item in event.supply_sources}
        props = {item.id: item for item in event.props}
        npcs = {item.id for item in event.npcs}
        requested_resources: set[str] = set()
        for step in steps:
            if not isinstance(step, (PublishInvitationStep, OpenResourceDiscussionStep)):
                continue
            facility_id = (
                step.facility_id if isinstance(step, PublishInvitationStep) else step.resource_id
            )
            permission = next(
                (item for item in self.policy.notices if item.source_id == step.source_id), None
            )
            if (
                step.source_id not in sources
                or facility_id not in props
                or permission is None
                or facility_id not in permission.facility_ids
            ):
                raise ValueError("公告缺少本事件有权限的真实来源或目的设施。")
            if not event.supports(step.kind):
                raise ValueError("此模板没有启用该社会能力。")
            if isinstance(step, PublishInvitationStep):
                profile = next(
                    (item for item in self.policy.meeting_profiles if item.id == step.profile_id),
                    None,
                )
                if profile is None or facility_id not in profile.facility_ids:
                    raise ValueError("邀请只能采用该设施已实现的活动配置。")
                if (
                    len(set(step.audience_ids)) != len(step.audience_ids)
                    or not set(step.audience_ids) <= npcs
                ):
                    raise ValueError("邀请听众必须完整、唯一且属于本事件。")
            else:
                governance = next(
                    (item for item in self.policy.governance if item.resource_id == facility_id),
                    None,
                )
                if governance is None or governance.version != step.governance_version:
                    raise ValueError("该资源没有这项既有协商权限。")
                if (
                    facility_id in requested_resources
                    or any(item.resource_id == facility_id for item in event.social.rules)
                    or any(
                        item.resource_id == facility_id
                        and item.status
                        in {"publishing", "nominating", "voting", "awaiting_authorization"}
                        for item in event.social.discussions
                    )
                ):
                    raise ValueError("该资源已有办法或尚未结束的协商，首片不能重复修订。")
                requested_resources.add(facility_id)
            if traffic_enabled(event):
                if self.courier is None:
                    raise ValueError("公告缺少统一通路执行器，不能绕过通行容量。")
                self.courier.preflight(event, step.source_id, facility_id)

    def admit(self, event: "EventState", plan: "AdminPlan") -> SocialDelta | None:
        if (plan.event_id, plan.epoch) != (event.event_id, event.epoch):
            raise ValueError("社会计划对应的事件或生命周期已失效。")
        self.preflight(event, plan.steps)
        steps: list[tuple[int, SocialStep]] = [
            (index, item)
            for index, item in enumerate(plan.steps)
            if isinstance(item, (PublishInvitationStep, OpenResourceDiscussionStep))
        ]
        if not steps:
            return None
        if any(item.request_id == plan.request_id for item in event.social.notices):
            raise ValueError("该请求已经建立公告过程，不能重复派送。")
        state = event.social
        notices, invitations, discussions = (
            list(state.notices),
            list(state.invitations),
            list(state.discussions),
        )
        requests: list[CourierRequest] = []
        for index, step in steps:
            facility_id = (
                step.facility_id if isinstance(step, PublishInvitationStep) else step.resource_id
            )
            source = next(item for item in event.supply_sources if item.id == step.source_id)
            prop = next(item for item in event.props if item.id == facility_id)
            notice_id, subject_id = new_id(event), new_id(event)
            departed = event.simulation_time_ms + source.dispatch_delay_ms
            notice = NoticeState(
                id=notice_id,
                request_id=plan.request_id,
                step_index=index,
                kind="invitation"
                if isinstance(step, PublishInvitationStep)
                else "resource_discussion",
                subject_id=subject_id,
                source_id=source.id,
                facility_id=prop.id,
                journey_id=notice_id if traffic_enabled(event) else None,
                origin_x=source.x,
                origin_y=source.y,
                target_x=prop.x,
                target_y=prop.y,
                x=source.x,
                y=source.y,
                departed_at_ms=departed,
                arrival_at_ms=departed
                + ceil(
                    hypot(prop.x - source.x, prop.y - source.y)
                    / source.speed_pixels_per_second
                    * 1000
                ),
            )
            notices.append(notice)
            if notice.journey_id is not None:
                requests.append(
                    CourierRequest(
                        notice_id=notice.id,
                        source_id=source.id,
                        destination_id=prop.id,
                        departed_at_ms=departed,
                        speed=source.speed_pixels_per_second,
                    )
                )
            if isinstance(step, PublishInvitationStep):
                invitations.append(
                    InvitationState(
                        id=subject_id,
                        notice_id=notice_id,
                        source_id=source.id,
                        facility_id=prop.id,
                        audience_ids=step.audience_ids,
                        title=step.title,
                        topic=step.topic,
                        profile_id=step.profile_id,
                    )
                )
            else:
                rule = next(item for item in self.policy.governance if item.resource_id == prop.id)
                discussions.append(
                    ResourceDiscussionState(
                        id=subject_id,
                        notice_id=notice_id,
                        resource_id=prop.id,
                        governance_version=rule.version,
                        proposer_ids=rule.proposer_ids,
                        voter_ids=rule.voter_ids,
                        owner_id=rule.owner_id,
                        topic=step.topic,
                    )
                )
        return SocialDelta(
            state=updated(state, notices=notices, invitations=invitations, discussions=discussions),
            courier_requests=requests,
        )

    def advance(self, event: "EventState") -> SocialDelta | None:
        state = event.social
        invitation: InvitationState | None
        discussion: ResourceDiscussionState | None
        if event.outcome == "failure" or event.simulation_mode == "stopped":
            return None
        notices, invitations, discussions = (
            list(state.notices),
            list(state.invitations),
            list(state.discussions),
        )
        facts: list[FactProposal] = []
        boards = list(state.boards)
        for index, notice in enumerate(notices):
            if notice.status != "in_transit":
                continue
            source = next(
                (item for item in event.supply_sources if item.id == notice.source_id), None
            )
            prop = next((item for item in event.props if item.id == notice.facility_id), None)
            if (
                source is None
                or prop is None
                or (prop.x, prop.y) != (notice.target_x, notice.target_y)
            ):
                notices[index] = updated(notice, status="blocked")
                invitations = [
                    updated(item, status="blocked") if item.id == notice.subject_id else item
                    for item in invitations
                ]
                discussions = [
                    updated(item, status="blocked") if item.id == notice.subject_id else item
                    for item in discussions
                ]
                continue
            if notice.journey_id is not None or traffic_enabled(event):
                if self.courier is None:
                    raise ValueError("公告不能绕过已启用的统一通路。")
                progress = self.courier.progress(event, notice)
            else:
                duration = notice.arrival_at_ms - notice.departed_at_ms - notice.held_ms
                elapsed = max(0, event.simulation_time_ms - notice.departed_at_ms - notice.held_ms)
                fraction = min(1.0, elapsed / duration) if duration else 1.0
                arrived = event.simulation_time_ms >= notice.arrival_at_ms
                progress = CourierProgress(
                    x=notice.origin_x + (notice.target_x - notice.origin_x) * fraction,
                    y=notice.origin_y + (notice.target_y - notice.origin_y) * fraction,
                    picked_up=event.simulation_time_ms >= notice.departed_at_ms,
                    arrived=arrived,
                    arrived_at_ms=notice.arrival_at_ms if arrived else None,
                )
            notice = updated(notice, x=progress.x, y=progress.y, picked_up=progress.picked_up)
            if progress.arrived:
                at = progress.arrived_at_ms
                if at is None or at > event.simulation_time_ms:
                    raise ValueError("公告没有实际到达证据，不能先张贴。")
                listeners = progress.listener_ids
                if listeners is None and at < event.simulation_time_ms:
                    # Only stationary spans are provable without the shared traffic port.
                    # Everyone else may read the unchanged board at the current time.
                    listeners = [
                        npc.id
                        for npc in event.npcs
                        if hypot(npc.x - prop.x, npc.y - prop.y) <= 250
                        and (
                            npc.intent is None
                            or (npc.intent.kind != "move" and npc.intent.started_at_ms <= at)
                        )
                    ]
                if notice.kind == "invitation":
                    invitation = next(item for item in invitations if item.id == notice.subject_id)
                    profile = next(
                        item
                        for item in self.policy.meeting_profiles
                        if item.id == invitation.profile_id
                    )
                    fact = proposal(
                        event,
                        kind="invitation_published",
                        text=f"{source.name}送来的公告已在{prop.name}张贴：{invitation.title}。{invitation.topic}是否接受、承诺和参加，由每个人自己决定。",
                        source=source.id,
                        x=prop.x,
                        y=prop.y,
                        listener_ids=listeners,
                        at_ms=at,
                    )
                    invitation = updated(
                        invitation,
                        status="open",
                        response_deadline_at_ms=at + profile.response_window_ms,
                        starts_at_ms=at + profile.response_window_ms,
                        ends_at_ms=at + profile.response_window_ms + profile.activity_window_ms,
                        evidence_ids=[fact.id],
                    )
                    invitations = [
                        invitation if item.id == invitation.id else item for item in invitations
                    ]
                elif notice.kind == "resource_discussion":
                    discussion = next(item for item in discussions if item.id == notice.subject_id)
                    rule = next(
                        item for item in self.policy.governance if item.resource_id == prop.id
                    )
                    fact = proposal(
                        event,
                        kind="resource_discussion_published",
                        text=f"{source.name}在{prop.name}张贴协商议题：{discussion.topic}。提案、表决和授权均需相关人物自己的实际选择。",
                        source=source.id,
                        x=prop.x,
                        y=prop.y,
                        listener_ids=listeners,
                        at_ms=at,
                    )
                    discussion = updated(
                        discussion,
                        status="nominating",
                        nomination_deadline_at_ms=at + rule.nomination_ms,
                        voting_deadline_at_ms=at + rule.nomination_ms + rule.voting_ms,
                        authorization_deadline_at_ms=at
                        + rule.nomination_ms
                        + rule.voting_ms
                        + rule.authorization_ms,
                        evidence_ids=[fact.id],
                    )
                    discussions = [
                        discussion if item.id == discussion.id else item for item in discussions
                    ]
                else:
                    invitation = next(
                        (item for item in invitations if item.id == notice.subject_id), None
                    )
                    discussion = next(
                        (item for item in discussions if item.id == notice.subject_id), None
                    )
                    original_evidence = (
                        invitation.evidence_ids
                        if invitation
                        else discussion.evidence_ids
                        if discussion
                        else []
                    )
                    fact = proposal(
                        event,
                        kind="social_opportunity_cancelled",
                        text=f"{source.name}在{prop.name}张贴撤回公告：原社会机会的未来部分已取消；已经发生的选择、承诺、停留、选票及授权记录保留。",
                        source=source.id,
                        x=prop.x,
                        y=prop.y,
                        evidence_ids=original_evidence,
                        listener_ids=listeners,
                        at_ms=at,
                    )
                    invitations = [
                        updated(
                            item, status="cancelled", evidence_ids=[*item.evidence_ids, fact.id]
                        )
                        if item.id == notice.subject_id
                        and item.status not in {"closed", "cancelled"}
                        else item
                        for item in invitations
                    ]
                    discussions = [
                        updated(
                            item,
                            status="cancelled",
                            reason="来源实际送达撤回公告。",
                            evidence_ids=[*item.evidence_ids, fact.id],
                        )
                        if item.id == notice.subject_id
                        and item.status not in {"active", "rejected", "expired", "cancelled"}
                        else item
                        for item in discussions
                    ]
                notice = updated(
                    notice, status="posted", published_at_ms=at, published_fact_id=fact.id
                )
                facts.append(fact)
                boards.append(BoardEntry(fact_id=fact.id, location_id=prop.id))
            notices[index] = notice
        locations: dict[str, Prop | SupplySource] = {item.id: item for item in event.props}
        locations.update({item.id: item for item in event.supply_sources})
        existing = {item.id: item for item in event.facts}
        for board in boards:
            location, original = locations.get(board.location_id), existing.get(board.fact_id)
            if location is None or original is None:
                continue
            for npc in event.npcs:
                if hypot(npc.x - location.x, npc.y - location.y) <= 250 and not known(
                    event, npc.id, original.id
                ):
                    facts.append(
                        proposal(
                            event,
                            kind="social_read",
                            text=f"{npc.name}在此时实际读到公告：{original.text}",
                            source=original.id,
                            x=npc.x,
                            y=npc.y,
                            actor_ids=[npc.id],
                            listener_ids=[npc.id],
                            public=False,
                            evidence_ids=[original.id],
                        )
                    )
        changed = updated(
            state,
            notices=notices,
            invitations=invitations,
            discussions=discussions,
            boards=boards,
            last_advanced_at_ms=event.simulation_time_ms,
        )
        occupancies: list[OccupancyPatch] = []
        intents: list[PhysicalIntentPatch] = []
        for advance in (
            lambda candidate: self._advance_commitments(candidate, facts),
            self._advance_discussions,
            self._advance_seats,
        ):
            candidate = event.model_copy(update={"social": changed})
            delta = advance(candidate)
            if delta is not None:
                changed = delta.state
                facts.extend(delta.facts)
                occupancies.extend(delta.occupancies)
                intents.extend(delta.intents)
        if changed == state and not facts and not occupancies and not intents:
            return None
        return SocialDelta(state=changed, facts=facts, occupancies=occupancies, intents=intents)

    def choices(self, event: "EventState", npc_id: str) -> SocialChoiceView:
        if event.outcome == "failure" or event.simulation_mode == "stopped":
            return SocialChoiceView()
        npc = next(item for item in event.npcs if item.id == npc_id)
        state, now = event.social, event.simulation_time_ms
        actions: list[SocialAction] = []
        observations: list[dict[str, object]] = []

        def action(code: str, label: str, target: str) -> None:
            actions.append(SocialAction(id=code, label=label, target_id=target))

        for invitation in state.invitations:
            if not known(event, npc_id, next(iter(invitation.evidence_ids), None)):
                continue
            visible_status = (
                "closed"
                if invitation.ends_at_ms is not None and now >= invitation.ends_at_ms
                else "active"
                if invitation.starts_at_ms is not None and now >= invitation.starts_at_ms
                else "open"
            )
            if invitation.status == "cancelled" and any(
                notice.subject_id == invitation.id
                and notice.kind == "cancellation"
                and known(event, npc_id, notice.published_fact_id)
                for notice in state.notices
            ):
                visible_status = "cancelled"
            observations.append(
                {
                    "id": invitation.id,
                    "kind": "known_invitation",
                    "title": invitation.title,
                    "topic": invitation.topic,
                    "facility_id": invitation.facility_id,
                    "starts_at_ms": invitation.starts_at_ms,
                    "ends_at_ms": invitation.ends_at_ms,
                    "status": visible_status,
                    "evidence_ids": [
                        identity
                        for identity in invitation.evidence_ids
                        if known(event, npc_id, identity)
                    ],
                }
            )
            response = next(
                (
                    item
                    for item in state.invitation_responses
                    if item.invitation_id == invitation.id and item.npc_id == npc_id
                ),
                None,
            )
            has_commitment = any(
                item.invitation_id == invitation.id and item.promisor_id == npc_id
                for item in state.commitments
            )
            if (
                npc_id in invitation.audience_ids
                and invitation.status == "open"
                and invitation.response_deadline_at_ms is not None
                and now < invitation.response_deadline_at_ms
            ):
                if response is None:
                    action(
                        f"accept_invitation:{invitation.id}",
                        "接受邀请，只表达参加意向",
                        invitation.id,
                    )
                    action(f"decline_invitation:{invitation.id}", "自主拒绝邀请", invitation.id)
                if not has_commitment and (response is None or response.choice == "accepted"):
                    profile = next(
                        item
                        for item in self.policy.meeting_profiles
                        if item.id == invitation.profile_id
                    )
                    action(
                        f"promise_attendance:{invitation.id}",
                        "自主承诺在活动窗口内实际使用设施，"
                        f"连续停留{profile.required_stay_ms / 1000:g}秒",
                        invitation.id,
                    )
        for record in state.commitments:
            if record.promisor_id != npc_id:
                continue
            commitment = self._perceived_commitment(event, record)
            if commitment is None:
                continue
            observations.append({**commitment.model_dump(), "kind": "own_commitment"})
            action(
                f"withdraw_commitment:{commitment.id}",
                "自主撤回尚未完成的承诺，保留已经发生的记录",
                commitment.id,
            )
            if self._using(event, npc_id, commitment.facility_id):
                action(
                    f"continue_commitment:{commitment.id}",
                    "继续当前实际停留，不延长座位期限",
                    commitment.id,
                )
        for discussion in state.discussions:
            if not known(event, npc_id, next(iter(discussion.evidence_ids), None)):
                continue
            prop = next(item for item in event.props if item.id == discussion.resource_id)
            visible_status = (
                "nominating"
                if discussion.nomination_deadline_at_ms is not None
                and now < discussion.nomination_deadline_at_ms
                else "voting"
                if discussion.voting_deadline_at_ms is not None
                and now < discussion.voting_deadline_at_ms
                else "awaiting_result"
            )
            if known(event, npc_id, discussion.selection_fact_id):
                visible_status = (
                    "awaiting_authorization" if discussion.selected_proposal_id else "rejected"
                )
            if any(known(event, npc_id, identity) for identity in discussion.evidence_ids[1:]):
                known_terminal = [
                    fact
                    for fact in event.facts
                    if fact.id in discussion.evidence_ids
                    and known(event, npc_id, fact.id)
                    and fact.kind
                    in {
                        "rule_authorized",
                        "rule_authorization_refused",
                        "rule_discussion_ended",
                        "social_opportunity_cancelled",
                    }
                ]
                if known_terminal:
                    visible_status = {
                        "rule_authorized": "active",
                        "rule_authorization_refused": "rejected",
                        "rule_discussion_ended": "expired",
                        "social_opportunity_cancelled": "cancelled",
                    }[known_terminal[-1].kind]
            observations.append(
                {
                    "id": discussion.id,
                    "kind": "known_resource_discussion",
                    "resource_id": discussion.resource_id,
                    "topic": discussion.topic,
                    "status": visible_status,
                    "nomination_deadline_at_ms": discussion.nomination_deadline_at_ms,
                    "voting_deadline_at_ms": discussion.voting_deadline_at_ms,
                }
            )
            if hypot(npc.x - prop.x, npc.y - prop.y) > 70:
                continue
            governance = next(
                item for item in self.policy.governance if item.resource_id == prop.id
            )
            if (
                discussion.status == "nominating"
                and discussion.nomination_deadline_at_ms is not None
                and now < discussion.nomination_deadline_at_ms
                and npc_id in discussion.proposer_ids
                and len(discussion.proposal_ids) < 2
                and not any(
                    item.discussion_id == discussion.id and item.proposer_id == npc_id
                    for item in state.proposals
                )
            ):
                for turn in governance.turn_options_ms:
                    action(
                        f"propose_rule:{discussion.id}:{turn}",
                        f"提出按申请先后、每次使用{turn / 1000:g}秒的轮换方案",
                        discussion.id,
                    )
            if (
                discussion.status == "voting"
                and discussion.voting_deadline_at_ms is not None
                and now < discussion.voting_deadline_at_ms
                and npc_id in discussion.voter_ids
                and not any(
                    item.discussion_id == discussion.id and item.npc_id == npc_id
                    for item in state.ballots
                )
            ):
                for item in state.proposals:
                    if item.discussion_id == discussion.id and known(event, npc_id, item.fact_id):
                        action(
                            f"vote_rule:{item.id}",
                            f"支持已知的每次{item.turn_ms / 1000:g}秒轮换提案",
                            item.id,
                        )
                action(f"oppose_rules:{discussion.id}", "明确反对这次全部轮换方案", discussion.id)
                action(
                    f"abstain_rule:{discussion.id}", "明确选择弃权，和未回应分别记录", discussion.id
                )
            selected = next(
                (item for item in state.proposals if item.id == discussion.selected_proposal_id),
                None,
            )
            if (
                discussion.status == "awaiting_authorization"
                and discussion.owner_id == npc_id
                and selected is not None
                and known(event, npc_id, selected.fact_id)
                and known(event, npc_id, discussion.selection_fact_id)
                and discussion.authorization_deadline_at_ms is not None
                and now < discussion.authorization_deadline_at_ms
            ):
                action(f"authorize_rule:{selected.id}", "独立批准程序选出的实际方案", selected.id)
                action(
                    f"refuse_authorization:{selected.id}",
                    "独立拒绝授权，程序不强制批准",
                    selected.id,
                )
        for rule in state.rules:
            if not known(event, npc_id, rule.authorization_fact_id):
                continue
            governance = next(
                item for item in self.policy.governance if item.resource_id == rule.resource_id
            )
            prop = next(item for item in event.props if item.id == rule.resource_id)
            observations.append({"kind": "known_resource_rule", **rule.model_dump()})
            active = next(
                (
                    item
                    for item in state.seat_claims
                    if item.npc_id == npc_id and item.status in {"using", "queued"}
                ),
                None,
            )
            if (
                npc_id in governance.user_ids
                and active is None
                and hypot(npc.x - prop.x, npc.y - prop.y) <= 70
            ):
                action(
                    f"request_seat:{rule.id}",
                    "自主申请座位；有空位即使用，否则按申请顺序等候",
                    rule.id,
                )
            if not any(
                item.kind == "rule_objection"
                and item.source == npc_id
                and rule.authorization_fact_id in item.evidence_ids
                for item in event.facts
            ):
                action(f"object_rule:{rule.id}", "公开表示异议，保留当前活动和已有规则", rule.id)
        for claim in state.seat_claims:
            if claim.npc_id != npc_id:
                continue
            if claim.status == "queued":
                action(f"continue_queue:{claim.id}", "继续原申请：保持等候，有空位时入座", claim.id)
                action(f"cancel_queue:{claim.id}", "自主取消尚未获得的座位申请", claim.id)
            elif claim.status == "using" and self._using(event, npc_id, claim.resource_id):
                action(f"continue_seat:{claim.id}", "继续当前实际占位，不延长使用期限", claim.id)
                action(f"release_seat:{claim.id}", "自主提前释放自己实际使用的位置", claim.id)
        return SocialChoiceView(observations=observations, actions=actions)

    @staticmethod
    def _perceived_commitment(
        event: "EventState",
        commitment: CommitmentState,
    ) -> CommitmentState | None:
        """Project a person's own promise only from material they actually know."""
        evidence = [
            identity
            for identity in commitment.evidence_ids
            if known(event, commitment.promisor_id, identity)
        ]
        if commitment.status not in {"promised", "performing"}:
            terminal_known = any(
                fact.id in evidence
                and fact.kind
                in {
                    "commitment_fulfilled",
                    "commitment_withdrawn",
                    "commitment_interrupted",
                    "commitment_unfulfilled",
                }
                for fact in event.facts
            )
            cancellation_known = any(
                notice.subject_id == commitment.invitation_id
                and notice.kind == "cancellation"
                and known(event, commitment.promisor_id, notice.published_fact_id)
                for notice in event.social.notices
            )
            if (
                terminal_known
                or cancellation_known
                or event.simulation_time_ms >= commitment.deadline_at_ms
            ):
                return None
            return updated(
                commitment,
                status="performing" if commitment.performing_since_ms is not None else "promised",
                ended_at_ms=None,
                reason="",
                last_progress_at_ms=max(
                    [commitment.promised_at_ms]
                    + [fact.simulation_time_ms for fact in event.facts if fact.id in evidence]
                ),
                evidence_ids=evidence,
            )
        return updated(commitment, evidence_ids=evidence)

    @staticmethod
    def _using(event: "EventState", npc_id: str, resource_id: str) -> bool:
        npc = next(item for item in event.npcs if item.id == npc_id)
        prop = next((item for item in event.props if item.id == resource_id), None)
        return bool(
            prop is not None
            and npc_id in prop.occupants
            and npc.intent is not None
            and npc.intent.kind == "use"
            and npc.intent.status == "active"
            and npc.intent.target_id == resource_id
        )

    def blocks_use(self, event: "EventState", resource_id: str) -> bool:
        return any(item.resource_id == resource_id for item in event.social.rules)

    def execute(self, event: "EventState", npc_id: str, option: str) -> SocialDelta:
        if option not in {item.id for item in self.choices(event, npc_id).actions}:
            raise ValueError("该人物没有选择当前仍合法的社会行动。")
        kind, _, target = option.partition(":")
        state, now = event.social, event.simulation_time_ms
        npc = next(item for item in event.npcs if item.id == npc_id)
        if kind in {"accept_invitation", "decline_invitation", "promise_attendance"}:
            invitation = next(item for item in state.invitations if item.id == target)
            facts: list[FactProposal] = []
            responses = list(state.invitation_responses)
            commitments = list(state.commitments)
            if not any(
                item.invitation_id == target and item.npc_id == npc_id for item in responses
            ):
                accepted = kind != "decline_invitation"
                fact = proposal(
                    event,
                    kind="invitation_response",
                    text=f"{npc.name}自主{'接受' if accepted else '拒绝'}邀请“{invitation.title}”；"
                    "这只是本人的参加意向。",
                    source=npc_id,
                    x=npc.x,
                    y=npc.y,
                    actor_ids=[npc_id],
                    evidence_ids=invitation.evidence_ids,
                )
                responses.append(
                    InvitationResponse(
                        id=new_id(event),
                        invitation_id=target,
                        npc_id=npc_id,
                        choice="accepted" if accepted else "declined",
                        simulation_time_ms=now,
                        fact_id=fact.id,
                    )
                )
                facts.append(fact)
            if kind == "promise_attendance":
                profile = next(
                    item
                    for item in self.policy.meeting_profiles
                    if item.id == invitation.profile_id
                )
                if invitation.starts_at_ms is None or invitation.ends_at_ms is None:
                    raise ValueError("公告尚未形成真实的活动时间，不能承诺。")
                fact = proposal(
                    event,
                    kind="commitment_promised",
                    text=f"{npc.name}自主承诺：在“{invitation.title}”活动窗口内，"
                    f"实际使用约定设施并连续停留{profile.required_stay_ms / 1000:g}秒。",
                    source=npc_id,
                    x=npc.x,
                    y=npc.y,
                    actor_ids=[npc_id],
                    evidence_ids=[
                        *invitation.evidence_ids,
                        *[
                            item.fact_id
                            for item in responses
                            if item.invitation_id == target and item.npc_id == npc_id
                        ],
                    ],
                )
                commitments.append(
                    CommitmentState(
                        id=new_id(event),
                        invitation_id=target,
                        promisor_id=npc_id,
                        beneficiary_ids=[item for item in invitation.audience_ids if item != npc_id]
                        or [invitation.source_id],
                        facility_id=invitation.facility_id,
                        required_stay_ms=profile.required_stay_ms,
                        promised_at_ms=now,
                        declared_starts_at_ms=invitation.starts_at_ms,
                        declared_deadline_at_ms=invitation.ends_at_ms,
                        starts_at_ms=invitation.starts_at_ms,
                        deadline_at_ms=invitation.ends_at_ms,
                        last_progress_at_ms=now,
                        evidence_ids=[fact.id],
                    )
                )
                facts.append(fact)
            return SocialDelta(
                state=updated(state, invitation_responses=responses, commitments=commitments),
                facts=facts,
            )
        if kind in {"continue_commitment", "continue_queue", "continue_seat"}:
            return SocialDelta(state=state)
        if kind == "withdraw_commitment":
            commitment = next(item for item in state.commitments if item.id == target)
            perceived = self._perceived_commitment(event, commitment)
            if perceived is None:
                raise ValueError("本人没有尚未结束的已知承诺。")
            fact = proposal(
                event,
                kind="commitment_withdrawn",
                text=f"{npc.name}自主撤回尚未完成的停留承诺；"
                f"已发生的承诺与{commitment.progress_ms / 1000:g}秒停留保留。",
                source=npc_id,
                x=npc.x,
                y=npc.y,
                actor_ids=[npc_id],
                evidence_ids=perceived.evidence_ids,
            )
            delta = (
                self.release_seat(event, npc_id, commitment.facility_id)
                if self._using(event, npc_id, commitment.facility_id)
                else SocialDelta(state=state)
            )
            return updated(
                delta,
                state=updated(
                    delta.state,
                    commitments=[
                        updated(
                            item,
                            status="withdrawn",
                            ended_at_ms=now,
                            reason="本人自主撤回。",
                            evidence_ids=[*item.evidence_ids, fact.id],
                        )
                        if item.id == target and item.status in {"promised", "performing"}
                        else updated(item, evidence_ids=[*item.evidence_ids, fact.id])
                        if item.id == target
                        else item
                        for item in delta.state.commitments
                    ],
                ),
                facts=[*delta.facts, fact],
            )
        if kind == "request_seat":
            rule = next(item for item in state.rules if item.id == target)
            return self.request_seat(event, npc_id, rule.resource_id)
        if kind in {"cancel_queue", "release_seat"}:
            claim = next(item for item in state.seat_claims if item.id == target)
            return self.release_seat(event, npc_id, claim.resource_id)
        if kind == "object_rule":
            rule = next(item for item in state.rules if item.id == target)
            fact = proposal(
                event,
                kind="rule_objection",
                text=f"{npc.name}自主公开表示对当前座位轮换办法的异议；这不代表撤销已经授权的规则。",
                source=npc_id,
                x=npc.x,
                y=npc.y,
                actor_ids=[npc_id],
                evidence_ids=rule.evidence_ids,
            )
            return SocialDelta(state=state, facts=[fact])
        return self._execute_governance(event, npc_id, kind, target)

    def request_seat(
        self,
        event: "EventState",
        npc_id: str,
        resource_id: str,
        *,
        purpose: SeatPurpose = "facility_use",
    ) -> SocialDelta:
        npc = next(item for item in event.npcs if item.id == npc_id)
        prop = next((item for item in event.props if item.id == resource_id), None)
        state, now = event.social, event.simulation_time_ms
        if prop is None or hypot(npc.x - prop.x, npc.y - prop.y) > 70:
            raise ValueError("申请人必须实际到达已有设施的交互范围。")
        if event.outcome == "failure" or event.simulation_mode == "stopped":
            raise ValueError("事件已经停止，不能再申请座位。")
        if any(
            item.npc_id == npc_id and item.status in {"queued", "using"}
            for item in state.seat_claims
        ):
            raise ValueError("本人已经有活跃座位申请，不能重复占用或排队。")
        rule = next((item for item in state.rules if item.resource_id == resource_id), None)
        if rule is not None:
            governance = next(
                item for item in self.policy.governance if item.resource_id == resource_id
            )
            if npc_id not in governance.user_ids or not known(
                event, npc_id, rule.authorization_fact_id
            ):
                raise ValueError("本人尚未实际得知生效办法或没有本资源使用权限。")
        elif len(prop.occupants) >= prop.capacity and npc_id not in prop.occupants:
            raise ValueError("本设施还没有排队办法且位置已满。")
        # Existing queued applicants retain priority over a new arrival.
        immediate = (len(prop.occupants) < prop.capacity or npc_id in prop.occupants) and not any(
            item.resource_id == resource_id and item.status == "queued"
            for item in state.seat_claims
        )
        fact = proposal(
            event,
            kind="seat_requested",
            text=f"{npc.name}自主申请使用{prop.name}；"
            + ("现有空位，开始实际使用。" if immediate else "暂时无空位，按实际申请顺序等候。"),
            source=npc_id,
            x=npc.x,
            y=npc.y,
            actor_ids=[npc_id],
            evidence_ids=rule.evidence_ids if rule else [],
        )
        claim = SeatClaim(
            id=new_id(event),
            rule_id=rule.id if rule else None,
            resource_id=resource_id,
            npc_id=npc_id,
            purpose=purpose,
            sequence=state.next_sequence,
            requested_at_ms=now,
            status="using" if immediate else "queued",
            started_at_ms=now if immediate else None,
            expires_at_ms=now + rule.turn_ms if immediate and rule else None,
            evidence_ids=[fact.id],
        )
        occupancies = [
            OccupancyPatch(
                prop_id=item.id,
                occupants=[identity for identity in item.occupants if identity != npc_id],
            )
            for item in event.props
            if item.id != resource_id and npc_id in item.occupants
        ]
        if immediate:
            occupancies.append(
                OccupancyPatch(
                    prop_id=resource_id,
                    occupants=[*prop.occupants]
                    if npc_id in prop.occupants
                    else [*prop.occupants, npc_id],
                )
            )
        elif npc_id in prop.occupants:
            occupancies.append(
                OccupancyPatch(
                    prop_id=resource_id,
                    occupants=[identity for identity in prop.occupants if identity != npc_id],
                )
            )
        return SocialDelta(
            state=updated(
                state,
                seat_claims=[*state.seat_claims, claim],
                next_sequence=state.next_sequence + 1,
            ),
            occupancies=occupancies,
            intents=[
                PhysicalIntentPatch(
                    npc_id=npc_id,
                    kind="use" if immediate else "wait",
                    target_id=resource_id,
                    status="active" if immediate else "waiting",
                    started_at_ms=now,
                    purpose=purpose,
                )
            ],
            facts=[fact],
        )

    def release_seat(
        self,
        event: "EventState",
        npc_id: str,
        resource_id: str,
        *,
        at_ms: int | None = None,
        reason: str | None = None,
        voluntary: bool = True,
    ) -> SocialDelta:
        npc = next(item for item in event.npcs if item.id == npc_id)
        prop = next((item for item in event.props if item.id == resource_id), None)
        claim = next(
            (
                item
                for item in event.social.seat_claims
                if item.resource_id == resource_id
                and item.npc_id == npc_id
                and item.status in {"queued", "using"}
            ),
            None,
        )
        if prop is None or (claim is None and npc_id not in prop.occupants):
            raise ValueError("本人没有这里的实际占位或等候申请。")
        at = event.simulation_time_ms if at_ms is None else at_ms
        if not 0 <= at <= event.simulation_time_ms or (
            claim is not None and claim.started_at_ms is not None and at < claim.started_at_ms
        ):
            raise ValueError("座位结束时间不在已发生的真实使用区间。")
        queued = claim is not None and claim.status == "queued"
        fact = proposal(
            event,
            kind=("seat_cancelled" if queued else "seat_released") if voluntary else "seat_ended",
            text=f"{npc.name}自主"
            + ("取消尚未获得的座位申请。" if queued else "提前释放实际使用的位置。")
            if voluntary
            else f"{npc.name}的实际设施使用已结束：{reason or '当前活动已完成或中断。'}",
            source=npc_id if voluntary else prop.id,
            x=npc.x,
            y=npc.y,
            actor_ids=[npc_id],
            evidence_ids=claim.evidence_ids if claim else [],
            at_ms=at,
            listener_ids=[npc_id] if at != event.simulation_time_ms else None,
        )
        claims = [
            updated(
                item,
                status="cancelled" if queued else "released",
                ended_at_ms=at,
                evidence_ids=[*item.evidence_ids, fact.id],
            )
            if claim is not None and item.id == claim.id
            else item
            for item in event.social.seat_claims
        ]
        return SocialDelta(
            state=updated(event.social, seat_claims=claims),
            occupancies=[
                OccupancyPatch(
                    prop_id=resource_id,
                    occupants=[identity for identity in prop.occupants if identity != npc_id],
                )
            ],
            intents=[
                PhysicalIntentPatch(
                    npc_id=npc_id,
                    kind="wait",
                    status="waiting",
                    started_at_ms=event.simulation_time_ms,
                )
            ],
            facts=[fact],
        )

    def reconcile(self, event: "EventState") -> SocialDelta | None:
        """After a physical transition, end rights which the person actually left."""
        claims = list(event.social.seat_claims)
        facts: list[FactProposal] = []
        for index, claim in enumerate(claims):
            npc = next(item for item in event.npcs if item.id == claim.npc_id)
            prop = next(item for item in event.props if item.id == claim.resource_id)
            if claim.status == "using":
                valid = self._using(event, npc.id, prop.id)
            elif claim.status == "queued":
                valid = bool(
                    npc.intent is not None
                    and npc.intent.kind == "wait"
                    and npc.intent.target_id == prop.id
                    and hypot(npc.x - prop.x, npc.y - prop.y) <= 70
                )
            else:
                continue
            if valid:
                continue
            fact = proposal(
                event,
                kind="seat_departure",
                text=f"{npc.name}已实际改变活动或离开，原座位"
                + ("等候申请" if claim.status == "queued" else "使用权")
                + "结束。",
                source=npc.id,
                x=npc.x,
                y=npc.y,
                actor_ids=[npc.id],
                evidence_ids=claim.evidence_ids,
            )
            facts.append(fact)
            claims[index] = updated(
                claim,
                status="skipped" if claim.status == "queued" else "released",
                ended_at_ms=event.simulation_time_ms,
                evidence_ids=[*claim.evidence_ids, fact.id],
            )
        if claims == event.social.seat_claims:
            return None
        return SocialDelta(state=updated(event.social, seat_claims=claims), facts=facts)

    def _advance_seats(self, event: "EventState") -> SocialDelta | None:
        state, now = event.social, event.simulation_time_ms
        claims = list(state.seat_claims)
        occupants = {item.id: list(item.occupants) for item in event.props}
        intents: list[PhysicalIntentPatch] = []
        facts: list[FactProposal] = []
        for index, claim in enumerate(claims):
            if claim.status != "using" or claim.expires_at_ms is None or now < claim.expires_at_ms:
                continue
            npc = next(item for item in event.npcs if item.id == claim.npc_id)
            prop = next(item for item in event.props if item.id == claim.resource_id)
            occupants[prop.id] = [identity for identity in occupants[prop.id] if identity != npc.id]
            # Expiry is a program boundary, not a voluntary concession.
            fact = proposal(
                event,
                kind="seat_expired",
                text=f"{npc.name}在{prop.name}的使用时段已结束；程序释放位置，这不是本人主动让座。",
                source=prop.id,
                x=prop.x,
                y=prop.y,
                actor_ids=[npc.id],
                evidence_ids=claim.evidence_ids,
                at_ms=claim.expires_at_ms,
                listener_ids=[npc.id],
            )
            claims[index] = updated(
                claim,
                status="expired",
                ended_at_ms=claim.expires_at_ms,
                evidence_ids=[*claim.evidence_ids, fact.id],
            )
            facts.append(fact)
            if self._using(event, npc.id, prop.id):
                intents.append(
                    PhysicalIntentPatch(
                        npc_id=npc.id, kind="wait", status="waiting", started_at_ms=now
                    )
                )
        for original in sorted(
            (item for item in claims if item.status == "queued"),
            key=lambda item: item.sequence if item.sequence is not None else 0,
        ):
            index = next(index for index, item in enumerate(claims) if item.id == original.id)
            npc = next(item for item in event.npcs if item.id == original.npc_id)
            prop = next(item for item in event.props if item.id == original.resource_id)
            valid = bool(
                npc.intent is not None
                and npc.intent.kind == "wait"
                and npc.intent.target_id == prop.id
                and hypot(npc.x - prop.x, npc.y - prop.y) <= 70
            )
            if not valid:
                claims[index] = updated(original, status="skipped", ended_at_ms=now)
                continue
            if len(occupants[prop.id]) >= prop.capacity:
                continue
            rule = next((item for item in state.rules if item.id == original.rule_id), None)
            if rule is None:
                raise ValueError("等候申请缺少实际生效的分配办法。")
            fact = proposal(
                event,
                kind="seat_granted",
                text=f"{npc.name}的原申请按先后顺序获得{prop.name}当前空位，开始实际限时使用。",
                source=prop.id,
                x=prop.x,
                y=prop.y,
                actor_ids=[npc.id],
                evidence_ids=[*original.evidence_ids, rule.authorization_fact_id],
            )
            occupants[prop.id].append(npc.id)
            claims[index] = updated(
                original,
                status="using",
                started_at_ms=now,
                expires_at_ms=now + rule.turn_ms,
                evidence_ids=[*original.evidence_ids, fact.id],
            )
            intents.append(
                PhysicalIntentPatch(
                    npc_id=npc.id,
                    kind="use",
                    target_id=prop.id,
                    started_at_ms=now,
                    purpose=original.purpose,
                )
            )
            facts.append(fact)
        changed = updated(state, seat_claims=claims)
        if changed == state and not facts:
            return None
        patches = [
            OccupancyPatch(prop_id=item.id, occupants=occupants[item.id])
            for item in event.props
            if occupants[item.id] != item.occupants
        ]
        return SocialDelta(state=changed, occupancies=patches, intents=intents, facts=facts)

    def _execute_governance(
        self, event: "EventState", npc_id: str, kind: str, target: str
    ) -> SocialDelta:
        state, now = event.social, event.simulation_time_ms
        npc = next(item for item in event.npcs if item.id == npc_id)
        boards = list(state.boards)
        if kind == "propose_rule":
            discussion_id, _, variant = target.rpartition(":")
            discussion = next(item for item in state.discussions if item.id == discussion_id)
            prop = next(item for item in event.props if item.id == discussion.resource_id)
            turn = int(variant)
            fact = proposal(
                event,
                kind="rule_proposed",
                text=f"{npc.name}自主提出{prop.name}按实际申请先后使用、"
                f"每次{turn / 1000:g}秒的轮换方案。",
                source=npc_id,
                x=npc.x,
                y=npc.y,
                actor_ids=[npc_id],
                evidence_ids=discussion.evidence_ids,
            )
            item = RuleProposalState(
                id=new_id(event),
                discussion_id=discussion.id,
                proposer_id=npc_id,
                turn_ms=turn,
                proposed_at_ms=now,
                fact_id=fact.id,
            )
            boards.append(BoardEntry(fact_id=fact.id, location_id=prop.id))
            return SocialDelta(
                state=updated(
                    state,
                    proposals=[*state.proposals, item],
                    discussions=[
                        updated(row, proposal_ids=[*row.proposal_ids, item.id])
                        if row.id == discussion.id
                        else row
                        for row in state.discussions
                    ],
                    boards=boards,
                ),
                facts=[fact],
            )
        if kind in {"vote_rule", "oppose_rules", "abstain_rule"}:
            candidate = (
                next((item for item in state.proposals if item.id == target), None)
                if kind == "vote_rule"
                else None
            )
            discussion_id = candidate.discussion_id if candidate else target
            discussion = next(item for item in state.discussions if item.id == discussion_id)
            choice: Literal["support", "oppose_all", "abstain"] = (
                "support" if candidate else "oppose_all" if kind == "oppose_rules" else "abstain"
            )
            phrase = (
                f"支持每次{candidate.turn_ms / 1000:g}秒的实际提案"
                if candidate
                else "反对本次全部方案"
                if choice == "oppose_all"
                else "明确弃权"
            )
            fact = proposal(
                event,
                kind="rule_ballot",
                text=f"{npc.name}自主表决：{phrase}。未回应者没有被计为同意或弃权。",
                source=npc_id,
                x=npc.x,
                y=npc.y,
                actor_ids=[npc_id],
                evidence_ids=[
                    *discussion.evidence_ids,
                    *([candidate.fact_id] if candidate else []),
                ],
            )
            ballot = RuleBallot(
                id=new_id(event),
                discussion_id=discussion.id,
                npc_id=npc_id,
                choice=choice,
                proposal_id=candidate.id if candidate else None,
                cast_at_ms=now,
                fact_id=fact.id,
            )
            boards.append(BoardEntry(fact_id=fact.id, location_id=discussion.resource_id))
            return SocialDelta(
                state=updated(state, ballots=[*state.ballots, ballot], boards=boards), facts=[fact]
            )
        if kind in {"authorize_rule", "refuse_authorization"}:
            candidate = next(item for item in state.proposals if item.id == target)
            discussion = next(
                item for item in state.discussions if item.id == candidate.discussion_id
            )
            prop = next(item for item in event.props if item.id == discussion.resource_id)
            accepted = kind == "authorize_rule"
            evidence = list(
                dict.fromkeys(
                    [
                        *discussion.evidence_ids,
                        candidate.fact_id,
                        *([discussion.selection_fact_id] if discussion.selection_fact_id else []),
                    ]
                )
            )
            fact = proposal(
                event,
                kind="rule_authorized" if accepted else "rule_authorization_refused",
                text=f"{npc.name}自主{'批准' if accepted else '拒绝授权'}程序选出的"
                f"每次{candidate.turn_ms / 1000:g}秒轮换方案。"
                + ("规定程序已满足，不代表全员认同。" if accepted else "程序不会代其批准。"),
                source=npc_id,
                x=npc.x,
                y=npc.y,
                actor_ids=[npc_id],
                evidence_ids=evidence,
            )
            rules, claims = list(state.rules), list(state.seat_claims)
            if accepted:
                rule = ResourceRuleState(
                    id=new_id(event),
                    resource_id=prop.id,
                    discussion_id=discussion.id,
                    proposal_id=candidate.id,
                    authorized_by=npc_id,
                    turn_ms=candidate.turn_ms,
                    effective_at_ms=now,
                    authorization_fact_id=fact.id,
                    evidence_ids=[*evidence, fact.id],
                )
                rules.append(rule)
                for identity in prop.occupants:
                    occupant = next(item for item in event.npcs if item.id == identity)
                    old = next(
                        (
                            item
                            for item in claims
                            if item.npc_id == identity and item.status == "using"
                        ),
                        None,
                    )
                    if old is not None:
                        claims = [
                            updated(
                                item,
                                rule_id=rule.id,
                                expires_at_ms=now + rule.turn_ms,
                                evidence_ids=[*item.evidence_ids, fact.id],
                            )
                            if item.id == old.id
                            else item
                            for item in claims
                        ]
                    else:
                        claims.append(
                            SeatClaim(
                                id=new_id(event),
                                rule_id=rule.id,
                                resource_id=prop.id,
                                npc_id=identity,
                                origin="existing_use",
                                sequence=None,
                                requested_at_ms=None,
                                status="using",
                                started_at_ms=occupant.intent.started_at_ms
                                if occupant.intent
                                else now,
                                expires_at_ms=now + rule.turn_ms,
                                evidence_ids=[fact.id],
                            )
                        )
            boards.append(BoardEntry(fact_id=fact.id, location_id=prop.id))
            return SocialDelta(
                state=updated(
                    state,
                    rules=rules,
                    seat_claims=claims,
                    discussions=[
                        updated(
                            item,
                            status="active" if accepted else "rejected",
                            reason="授权人实际批准。" if accepted else "授权人自主拒绝。",
                            evidence_ids=[*item.evidence_ids, fact.id],
                        )
                        if item.id == discussion.id
                        else item
                        for item in state.discussions
                    ],
                    boards=boards,
                ),
                facts=[fact],
            )
        raise ValueError("没有这个已实现的社会能力。")

    def _advance_discussions(self, event: "EventState") -> SocialDelta | None:
        state, now = event.social, event.simulation_time_ms
        discussions = list(state.discussions)
        boards = list(state.boards)
        facts: list[FactProposal] = []
        for index, original in enumerate(discussions):
            item = original
            prop = next(prop for prop in event.props if prop.id == item.resource_id)
            governance = next(
                rule for rule in self.policy.governance if rule.resource_id == prop.id
            )
            if (
                item.status == "nominating"
                and item.nomination_deadline_at_ms is not None
                and now >= item.nomination_deadline_at_ms
            ):
                if not item.proposal_ids:
                    fact = proposal(
                        event,
                        kind="rule_discussion_ended",
                        text=f"{prop.name}的提名窗口结束，未收到实际提案；没有凭空建立规则。",
                        source=prop.id,
                        x=prop.x,
                        y=prop.y,
                        evidence_ids=item.evidence_ids,
                    )
                    facts.append(fact)
                    boards.append(BoardEntry(fact_id=fact.id, location_id=prop.id))
                    item = updated(
                        item,
                        status="expired",
                        reason="提名期限内没有实际提案。",
                        evidence_ids=[*item.evidence_ids, fact.id],
                    )
                else:
                    item = updated(item, status="voting")
            if (
                item.status == "voting"
                and item.voting_deadline_at_ms is not None
                and now >= item.voting_deadline_at_ms
            ):
                ballots = [row for row in state.ballots if row.discussion_id == item.id]
                proposals = [row for row in state.proposals if row.discussion_id == item.id]
                qualifying = [
                    row
                    for row in proposals
                    if len(ballots) >= governance.quorum
                    and sum(
                        ballot.choice == "support" and ballot.proposal_id == row.id
                        for ballot in ballots
                    )
                    >= governance.approval_votes
                ]
                selected = qualifying[0] if len(qualifying) == 1 else None
                fact = proposal(
                    event,
                    kind="rule_vote_result",
                    text=f"{prop.name}的表决期限已到，实际收到{len(ballots)}位人物的明确选票；"
                    + (
                        "一个提案满足法定人数和完整名单严格多数，仍须授权人自主批准。"
                        if selected
                        else "没有提案满足规定条件，不能建立规则。"
                    )
                    + "未回应不算同意或弃权。",
                    source=prop.id,
                    x=prop.x,
                    y=prop.y,
                    evidence_ids=[
                        *item.evidence_ids,
                        *[row.fact_id for row in ballots],
                        *[row.fact_id for row in proposals],
                    ],
                )
                facts.append(fact)
                boards.append(BoardEntry(fact_id=fact.id, location_id=prop.id))
                item = updated(
                    item,
                    status="awaiting_authorization" if selected else "rejected",
                    selected_proposal_id=selected.id if selected else None,
                    selection_fact_id=fact.id,
                    reason="等待授权人实际选择。" if selected else "实际选票未满足规定条件。",
                    evidence_ids=[*item.evidence_ids, fact.id],
                )
            if (
                item.status == "awaiting_authorization"
                and item.authorization_deadline_at_ms is not None
                and now >= item.authorization_deadline_at_ms
            ):
                fact = proposal(
                    event,
                    kind="rule_discussion_ended",
                    text=f"{prop.name}的授权窗口结束，未收到实际批准；不能把沉默当作授权。",
                    source=prop.id,
                    x=prop.x,
                    y=prop.y,
                    evidence_ids=item.evidence_ids,
                )
                facts.append(fact)
                boards.append(BoardEntry(fact_id=fact.id, location_id=prop.id))
                item = updated(
                    item,
                    status="expired",
                    reason="期限内未收到实际授权。",
                    evidence_ids=[*item.evidence_ids, fact.id],
                )
            discussions[index] = item
        changed = updated(state, discussions=discussions, boards=boards)
        return None if changed == state and not facts else SocialDelta(state=changed, facts=facts)

    def _stay_interval(
        self,
        event: "EventState",
        commitment: CommitmentState,
    ) -> tuple[int, int, bool] | None:
        """Include a just-ended physical claim before its final interval is credited."""
        npc = next(item for item in event.npcs if item.id == commitment.promisor_id)
        claims = [
            claim
            for claim in event.social.seat_claims
            if claim.npc_id == npc.id
            and claim.resource_id == commitment.facility_id
            and claim.started_at_ms is not None
        ]
        if self._using(event, npc.id, commitment.facility_id) and npc.intent is not None:
            current = next((claim for claim in claims if claim.status == "using"), None)
            end = min(
                event.simulation_time_ms,
                current.expires_at_ms
                if current is not None and current.expires_at_ms is not None
                else event.simulation_time_ms,
            )
            return (
                npc.intent.started_at_ms,
                end,
                end < event.simulation_time_ms
                or bool(current is not None and current.expires_at_ms == event.simulation_time_ms),
            )
        ended = [
            claim
            for claim in claims
            if claim.ended_at_ms is not None
            and claim.ended_at_ms > commitment.last_progress_at_ms
            and claim.ended_at_ms >= commitment.starts_at_ms
        ]
        if not ended:
            return None
        claim = max(ended, key=lambda item: item.ended_at_ms or 0)
        assert claim.started_at_ms is not None and claim.ended_at_ms is not None
        return claim.started_at_ms, claim.ended_at_ms, True

    def _advance_commitments(
        self,
        event: "EventState",
        pending_facts: Sequence[FactProposal] = (),
    ) -> SocialDelta | None:
        state, now = event.social, event.simulation_time_ms
        commitments = list(state.commitments)
        invitations = [
            updated(
                item,
                status="closed"
                if item.ends_at_ms is not None and now >= item.ends_at_ms
                else "active",
            )
            if item.status == "open" and item.starts_at_ms is not None and now >= item.starts_at_ms
            else updated(item, status="closed")
            if item.status == "active" and item.ends_at_ms is not None and now >= item.ends_at_ms
            else item
            for item in state.invitations
        ]
        facts: list[FactProposal] = []
        for index, commitment in enumerate(commitments):
            if commitment.status not in {"promised", "performing"}:
                continue
            npc = next(item for item in event.npcs if item.id == commitment.promisor_id)
            prop = next(item for item in event.props if item.id == commitment.facility_id)
            using = self._using(event, npc.id, prop.id)
            invitation = next(
                row for row in state.invitations if row.id == commitment.invitation_id
            )
            cancellations = [
                row
                for row in state.notices
                if row.subject_id == invitation.id
                and row.kind == "cancellation"
                and row.status == "posted"
                and row.published_at_ms is not None
            ]
            cancelled_at = (
                min(row.published_at_ms for row in cancellations if row.published_at_ms is not None)
                if cancellations
                else now
                if invitation.status == "cancelled"
                else None
            )
            item = commitment
            ended_at = now
            start = commitment.last_progress_at_ms
            interval = self._stay_interval(event, commitment)
            physical_end = None
            cancelled_by_notice = False
            if interval is not None:
                began, actual_end, ended = interval
                physical_end = actual_end if ended else None
                end = min(
                    actual_end,
                    commitment.deadline_at_ms,
                    cancelled_at if cancelled_at is not None else now,
                )
                start = max(commitment.last_progress_at_ms, commitment.starts_at_ms, began)
                elapsed = max(0, end - start)
                evidence = [
                    row.id
                    for row in event.facts
                    if row.kind in {"activity", "seat_requested", "seat_granted", "rest_started"}
                    and npc.id in row.npc_ids
                    and began <= row.simulation_time_ms <= end
                ]
                if end >= commitment.starts_at_ms and evidence:
                    item = updated(
                        item,
                        status="performing",
                        performing_since_ms=commitment.performing_since_ms
                        if commitment.performing_since_ms is not None
                        else max(commitment.starts_at_ms, began),
                        progress_ms=min(
                            commitment.required_stay_ms, commitment.progress_ms + elapsed
                        ),
                        last_progress_at_ms=now,
                        evidence_ids=list(dict.fromkeys([*commitment.evidence_ids, *evidence])),
                    )
            if item.progress_ms >= item.required_stay_ms:
                status, reason = "fulfilled", "约定窗口内的连续真实占位达到承诺时长。"
                ended_at = start + max(0, commitment.required_stay_ms - commitment.progress_ms)
            elif physical_end is not None or (commitment.status == "performing" and not using):
                status, reason = "interrupted", "实际占位已结束或人物改变了活动。"
                ended_at = physical_end if physical_end is not None else now
            elif cancelled_at is not None:
                cancelled_by_notice = True
                status, reason = "interrupted", "来源的撤回公告已实际送达，未来机会取消。"
                ended_at = cancelled_at
                item = updated(
                    item,
                    evidence_ids=list(
                        dict.fromkeys([*item.evidence_ids, *invitation.evidence_ids])
                    ),
                )
            elif now >= item.deadline_at_ms:
                status, reason = "unfulfilled", "活动窗口结束，实际连续停留尚未达到承诺时长。"
            else:
                commitments[index] = updated(item, last_progress_at_ms=now)
                continue
            source, x, y = npc.id, npc.x, npc.y
            listeners = [npc.id] if ended_at != now else None
            if cancelled_by_notice:
                source, x, y = invitation.source_id, prop.x, prop.y
                notice = (
                    min(cancellations, key=lambda row: row.published_at_ms or 0)
                    if cancellations
                    else None
                )
                proposed = next(
                    (
                        fact
                        for fact in pending_facts
                        if notice is not None and fact.id == notice.published_fact_id
                    ),
                    None,
                )
                recorded = next(
                    (
                        fact
                        for fact in event.facts
                        if notice is not None and fact.id == notice.published_fact_id
                    ),
                    None,
                )
                if proposed is not None and proposed.listener_ids is not None:
                    actual_witnesses = proposed.listener_ids
                elif proposed is not None and proposed.time_ms == now:
                    actual_witnesses = [
                        person.id
                        for person in event.npcs
                        if hypot(person.x - prop.x, person.y - prop.y) <= 250
                    ]
                elif recorded is not None:
                    actual_witnesses = recorded.witnesses
                else:
                    actual_witnesses = []
                listeners = [
                    identity
                    for identity in actual_witnesses
                    if known(event, identity, commitment.evidence_ids[0])
                ]
            fact = proposal(
                event,
                kind=f"commitment_{status}",
                text=f"{npc.name}的停留承诺"
                + (
                    "已履行"
                    if status == "fulfilled"
                    else "已中断"
                    if status == "interrupted"
                    else "在期限内未完成"
                )
                + f"：{reason} 已发生的承诺和{item.progress_ms / 1000:g}秒停留保留。",
                source=source,
                x=x,
                y=y,
                actor_ids=[npc.id],
                evidence_ids=item.evidence_ids,
                at_ms=ended_at,
                listener_ids=listeners,
            )
            commitments[index] = updated(
                item,
                status=status,
                reason=reason,
                ended_at_ms=ended_at,
                last_progress_at_ms=now,
                evidence_ids=[*item.evidence_ids, fact.id],
            )
            facts.append(fact)
        changed = updated(state, commitments=commitments, invitations=invitations)
        return None if changed == state and not facts else SocialDelta(state=changed, facts=facts)

    def cancel(self, event: "EventState", request_id: str) -> SocialDelta | None:
        state = event.social
        originals = [
            row
            for row in state.notices
            if row.request_id == request_id
            and row.kind != "cancellation"
            and not row.cancel_requested
            and row.status not in {"cancelled", "blocked"}
        ]
        if not originals:
            return None
        # Preflight all retractions before constructing any candidate.
        for row in originals:
            if (row.picked_up or row.status == "posted") and traffic_enabled(event):
                if self.courier is None:
                    raise ValueError("撤回公告缺少统一通路，不能瞬间送达。")
                self.courier.preflight(event, row.source_id, row.facility_id)
        notices = list(state.notices)
        invitations, discussions = list(state.invitations), list(state.discussions)
        requests: list[CourierRequest] = []
        for row in originals:
            index = next(index for index, item in enumerate(notices) if item.id == row.id)
            if not row.picked_up and row.status == "in_transit":
                notices[index] = updated(row, cancel_requested=True, status="cancelled")
                invitations = [
                    updated(item, status="cancelled") if item.id == row.subject_id else item
                    for item in invitations
                ]
                discussions = [
                    updated(item, status="cancelled", reason="未出发公告已取消。")
                    if item.id == row.subject_id
                    else item
                    for item in discussions
                ]
                continue
            notices[index] = updated(row, cancel_requested=True)
            discussion = next((item for item in discussions if item.id == row.subject_id), None)
            if discussion is not None and discussion.status in {
                "active",
                "rejected",
                "expired",
                "cancelled",
            }:
                # Administrator cancellation cannot erase another person's completed authorization.
                continue
            source = next(item for item in event.supply_sources if item.id == row.source_id)
            prop = next(item for item in event.props if item.id == row.facility_id)
            departed = event.simulation_time_ms + source.dispatch_delay_ms
            identity = new_id(event)
            retraction = NoticeState(
                id=identity,
                request_id=request_id,
                step_index=row.step_index,
                kind="cancellation",
                subject_id=row.subject_id,
                source_id=source.id,
                facility_id=prop.id,
                journey_id=identity if traffic_enabled(event) else None,
                origin_x=source.x,
                origin_y=source.y,
                target_x=prop.x,
                target_y=prop.y,
                x=source.x,
                y=source.y,
                departed_at_ms=departed,
                arrival_at_ms=departed
                + ceil(
                    hypot(prop.x - source.x, prop.y - source.y)
                    / source.speed_pixels_per_second
                    * 1000
                ),
            )
            notices.append(retraction)
            if retraction.journey_id is not None:
                requests.append(
                    CourierRequest(
                        notice_id=identity,
                        source_id=source.id,
                        destination_id=prop.id,
                        departed_at_ms=departed,
                        speed=source.speed_pixels_per_second,
                    )
                )
        return SocialDelta(
            state=updated(state, notices=notices, invitations=invitations, discussions=discussions),
            courier_requests=requests,
        )

    def hold(self, event: "EventState", elapsed_ms: int) -> SocialDelta | None:
        if elapsed_ms < 0:
            raise ValueError("冻结时间不能为负。")
        state = event.social
        previous_time = max(0, event.simulation_time_ms - elapsed_ms)
        notices = [
            updated(
                item,
                arrival_at_ms=item.arrival_at_ms + elapsed_ms,
                **(
                    {"held_ms": item.held_ms + elapsed_ms}
                    if item.picked_up
                    else {"departed_at_ms": item.departed_at_ms + elapsed_ms}
                ),
            )
            if item.status == "in_transit"
            else item
            for item in state.notices
        ]

        def future(value: int | None) -> int | None:
            return value + elapsed_ms if value is not None and value >= previous_time else value

        invitations = [
            updated(
                item,
                response_deadline_at_ms=future(item.response_deadline_at_ms),
                starts_at_ms=future(item.starts_at_ms),
                ends_at_ms=future(item.ends_at_ms),
            )
            if item.status in {"publishing", "open", "active"}
            else item
            for item in state.invitations
        ]
        commitments = [
            updated(
                item,
                starts_at_ms=future(item.starts_at_ms),
                deadline_at_ms=future(item.deadline_at_ms),
                held_ms=item.held_ms + elapsed_ms,
                last_progress_at_ms=event.simulation_time_ms,
            )
            if item.status in {"promised", "performing"}
            else item
            for item in state.commitments
        ]
        discussions = [
            updated(
                item,
                nomination_deadline_at_ms=future(item.nomination_deadline_at_ms),
                voting_deadline_at_ms=future(item.voting_deadline_at_ms),
                authorization_deadline_at_ms=future(item.authorization_deadline_at_ms),
            )
            if item.status in {"nominating", "voting", "awaiting_authorization"}
            else item
            for item in state.discussions
        ]
        claims = [
            updated(
                item, expires_at_ms=future(item.expires_at_ms), held_ms=item.held_ms + elapsed_ms
            )
            if item.status == "using"
            else item
            for item in state.seat_claims
        ]
        return SocialDelta(
            state=updated(
                state,
                notices=notices,
                invitations=invitations,
                commitments=commitments,
                discussions=discussions,
                seat_claims=claims,
                last_advanced_at_ms=event.simulation_time_ms,
            )
        )

    def public_view(self, event: "EventState") -> dict[str, Any]:
        state = event.social
        return {
            "notices": [item.model_dump() for item in state.notices],
            "invitations": [item.model_dump() for item in state.invitations],
            "responses": [item.model_dump() for item in state.invitation_responses],
            "commitments": [item.model_dump() for item in state.commitments],
            "discussions": [item.model_dump() for item in state.discussions],
            "proposals": [item.model_dump() for item in state.proposals],
            "ballots": [item.model_dump() for item in state.ballots],
            "rules": [item.model_dump() for item in state.rules],
            "resource_use": [item.model_dump() for item in state.seat_claims],
        }
