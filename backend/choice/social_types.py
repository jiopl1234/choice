"""Strict social values without an import of the world-state model."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from choice.values import Coordinate, FactProposal, Identifier, Text, ValueModel

PositiveTime = Annotated[int, Field(ge=1, le=600_000)]
SeatPurpose = Literal["facility_use", "social_stay", "rest", "watering"]


class NoticePermission(ValueModel):
    source_id: Identifier
    facility_ids: list[Identifier] = Field(min_length=1, max_length=100)


class MeetingProfile(ValueModel):
    id: Identifier
    facility_ids: list[Identifier] = Field(min_length=1, max_length=100)
    response_window_ms: PositiveTime = 30_000
    activity_window_ms: PositiveTime = 60_000
    required_stay_ms: PositiveTime = 5_000

    @model_validator(mode="after")
    def finite_meeting(self) -> "MeetingProfile":
        if self.required_stay_ms > self.activity_window_ms:
            raise ValueError("承诺停留时间不能超过活动窗口。")
        return self


class ResourceGovernance(ValueModel):
    resource_id: Identifier
    owner_id: Identifier
    proposer_ids: list[Identifier] = Field(min_length=1, max_length=100)
    voter_ids: list[Identifier] = Field(min_length=1, max_length=100)
    user_ids: list[Identifier] = Field(min_length=1, max_length=100)
    turn_options_ms: list[PositiveTime] = Field(default_factory=lambda: [5_000, 10_000])
    nomination_ms: PositiveTime = 20_000
    voting_ms: PositiveTime = 20_000
    authorization_ms: PositiveTime = 20_000
    quorum: int = Field(ge=1, le=100)
    approval_votes: int = Field(ge=1, le=100)
    version: Identifier = "1"

    @model_validator(mode="after")
    def valid_voting(self) -> "ResourceGovernance":
        lists = [self.proposer_ids, self.voter_ids, self.user_ids]
        if any(len(set(items)) != len(items) for items in lists) or len(
            set(self.turn_options_ms)
        ) != len(self.turn_options_ms):
            raise ValueError("社会权限名单和轮换选项不能重复。")
        if not 1 <= len(self.turn_options_ms) <= 2:
            raise ValueError("首片轮换规则只支持一到两个有限时段。")
        if not len(self.voter_ids) / 2 < self.approval_votes <= len(self.voter_ids):
            raise ValueError("规则赞成票必须达到完整投票名单的严格多数。")
        if self.quorum > len(self.voter_ids):
            raise ValueError("法定人数不能超过投票名单。")
        if self.owner_id not in set(self.proposer_ids + self.voter_ids + self.user_ids):
            raise ValueError("授权人必须是本资源的相关人物。")
        return self


class SocialPolicy(ValueModel):
    version: Literal["1"] = "1"
    notices: list[NoticePermission] = Field(default_factory=list, max_length=100)
    meeting_profiles: list[MeetingProfile] = Field(default_factory=list, max_length=20)
    governance: list[ResourceGovernance] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def unique_policy(self) -> "SocialPolicy":
        for items, attribute in (
            (self.notices, "source_id"),
            (self.meeting_profiles, "id"),
            (self.governance, "resource_id"),
        ):
            ids = [getattr(item, attribute) for item in items]
            if len(ids) != len(set(ids)):
                raise ValueError("社会政策身份不能重复。")
        for permission in self.notices:
            if len(set(permission.facility_ids)) != len(permission.facility_ids):
                raise ValueError("公告目的设施不能重复。")
        return self

    def bind(self, event_id: str) -> "SocialPolicy":
        def identity(seed: str) -> str:
            return seed if seed.startswith(event_id + ":") else f"{event_id}:{seed}"

        data = self.model_dump()
        for permission in data["notices"]:
            permission["source_id"] = identity(permission["source_id"])
            permission["facility_ids"] = list(map(identity, permission["facility_ids"]))
        for profile in data["meeting_profiles"]:
            profile["facility_ids"] = list(map(identity, profile["facility_ids"]))
        for rule in data["governance"]:
            for name in ("resource_id", "owner_id"):
                rule[name] = identity(rule[name])
            for name in ("proposer_ids", "voter_ids", "user_ids"):
                rule[name] = list(map(identity, rule[name]))
        return SocialPolicy.model_validate(data)


class PublishInvitationStep(ValueModel):
    kind: Literal["publish_invitation"] = "publish_invitation"
    source_id: Identifier
    facility_id: Identifier
    audience_ids: list[Identifier] = Field(min_length=1, max_length=20)
    title: Annotated[str, Field(min_length=1, max_length=100)]
    topic: Annotated[str, Field(min_length=1, max_length=400)]
    profile_id: Identifier


class OpenResourceDiscussionStep(ValueModel):
    kind: Literal["open_resource_discussion"] = "open_resource_discussion"
    source_id: Identifier
    resource_id: Identifier
    topic: Annotated[str, Field(min_length=1, max_length=400)]
    governance_version: Identifier


type SocialStep = PublishInvitationStep | OpenResourceDiscussionStep


class SocialAdminView(ValueModel):
    policy: SocialPolicy
    npc_ids: list[Identifier]


class NoticeState(ValueModel):
    id: Identifier
    request_id: Identifier
    step_index: int = Field(ge=0)
    kind: Literal["invitation", "resource_discussion", "cancellation"]
    subject_id: Identifier
    source_id: Identifier
    facility_id: Identifier
    journey_id: Identifier | None = None
    origin_x: Coordinate
    origin_y: Coordinate
    target_x: Coordinate
    target_y: Coordinate
    x: Coordinate
    y: Coordinate
    departed_at_ms: int = Field(ge=0)
    arrival_at_ms: int = Field(ge=0)
    held_ms: int = Field(default=0, ge=0)
    picked_up: bool = False
    cancel_requested: bool = False
    status: Literal["in_transit", "posted", "cancelled", "blocked"] = "in_transit"
    published_at_ms: int | None = Field(default=None, ge=0)
    published_fact_id: Identifier | None = None


class InvitationState(ValueModel):
    id: Identifier
    notice_id: Identifier
    source_id: Identifier
    facility_id: Identifier
    audience_ids: list[Identifier]
    title: Text
    topic: Text
    profile_id: Identifier
    status: Literal["publishing", "open", "active", "closed", "cancelled", "blocked"] = "publishing"
    response_deadline_at_ms: int | None = Field(default=None, ge=0)
    starts_at_ms: int | None = Field(default=None, ge=0)
    ends_at_ms: int | None = Field(default=None, ge=0)
    evidence_ids: list[Identifier] = Field(default_factory=list)


class InvitationResponse(ValueModel):
    id: Identifier
    invitation_id: Identifier
    npc_id: Identifier
    choice: Literal["accepted", "declined"]
    simulation_time_ms: int = Field(ge=0)
    fact_id: Identifier


class CommitmentState(ValueModel):
    id: Identifier
    invitation_id: Identifier
    promisor_id: Identifier
    beneficiary_ids: list[Identifier]
    kind: Literal["occupy_facility"] = "occupy_facility"
    facility_id: Identifier
    required_stay_ms: PositiveTime
    promised_at_ms: int = Field(ge=0)
    declared_starts_at_ms: int = Field(ge=0)
    declared_deadline_at_ms: int = Field(ge=0)
    starts_at_ms: int = Field(ge=0)
    deadline_at_ms: int = Field(ge=0)
    held_ms: int = Field(default=0, ge=0)
    performing_since_ms: int | None = Field(default=None, ge=0)
    progress_ms: int = Field(default=0, ge=0)
    last_progress_at_ms: int = Field(ge=0)
    status: Literal[
        "promised", "performing", "fulfilled", "withdrawn", "interrupted", "unfulfilled"
    ] = "promised"
    ended_at_ms: int | None = Field(default=None, ge=0)
    reason: str = ""
    evidence_ids: list[Identifier] = Field(default_factory=list)


class ResourceDiscussionState(ValueModel):
    id: Identifier
    notice_id: Identifier
    resource_id: Identifier
    governance_version: Identifier
    proposer_ids: list[Identifier]
    voter_ids: list[Identifier]
    owner_id: Identifier
    topic: Text
    status: Literal[
        "publishing",
        "nominating",
        "voting",
        "awaiting_authorization",
        "active",
        "rejected",
        "expired",
        "cancelled",
        "blocked",
    ] = "publishing"
    nomination_deadline_at_ms: int | None = Field(default=None, ge=0)
    voting_deadline_at_ms: int | None = Field(default=None, ge=0)
    authorization_deadline_at_ms: int | None = Field(default=None, ge=0)
    proposal_ids: list[Identifier] = Field(default_factory=list)
    selected_proposal_id: Identifier | None = None
    selection_fact_id: Identifier | None = None
    evidence_ids: list[Identifier] = Field(default_factory=list)
    reason: str = ""


class RuleProposalState(ValueModel):
    id: Identifier
    discussion_id: Identifier
    proposer_id: Identifier
    kind: Literal["fifo_timed_seat"] = "fifo_timed_seat"
    turn_ms: PositiveTime
    proposed_at_ms: int = Field(ge=0)
    fact_id: Identifier


class RuleBallot(ValueModel):
    id: Identifier
    discussion_id: Identifier
    npc_id: Identifier
    choice: Literal["support", "oppose_all", "abstain"]
    proposal_id: Identifier | None = None
    cast_at_ms: int = Field(ge=0)
    fact_id: Identifier

    @model_validator(mode="after")
    def genuine_ballot(self) -> "RuleBallot":
        if (self.choice == "support") != (self.proposal_id is not None):
            raise ValueError("只有真实支持票可以引用提案。")
        return self


class ResourceRuleState(ValueModel):
    id: Identifier
    resource_id: Identifier
    discussion_id: Identifier
    proposal_id: Identifier
    authorized_by: Identifier
    turn_ms: PositiveTime
    effective_at_ms: int = Field(ge=0)
    authorization_fact_id: Identifier
    evidence_ids: list[Identifier]
    version: Identifier = "1"


class SeatClaim(ValueModel):
    id: Identifier
    rule_id: Identifier | None = None
    resource_id: Identifier
    npc_id: Identifier
    origin: Literal["voluntary_request", "existing_use"] = "voluntary_request"
    purpose: SeatPurpose = "facility_use"
    sequence: int | None = Field(default=None, ge=0)
    requested_at_ms: int | None = Field(default=None, ge=0)
    status: Literal["queued", "using", "released", "expired", "cancelled", "skipped"]
    started_at_ms: int | None = Field(default=None, ge=0)
    expires_at_ms: int | None = Field(default=None, ge=0)
    held_ms: int = Field(default=0, ge=0)
    ended_at_ms: int | None = Field(default=None, ge=0)
    evidence_ids: list[Identifier] = Field(default_factory=list)


class BoardEntry(ValueModel):
    fact_id: Identifier
    location_id: Identifier


class SocialState(ValueModel):
    policy: SocialPolicy | None = None
    initialized: bool = False
    notices: list[NoticeState] = Field(default_factory=list)
    invitations: list[InvitationState] = Field(default_factory=list)
    invitation_responses: list[InvitationResponse] = Field(default_factory=list)
    commitments: list[CommitmentState] = Field(default_factory=list)
    discussions: list[ResourceDiscussionState] = Field(default_factory=list)
    proposals: list[RuleProposalState] = Field(default_factory=list)
    ballots: list[RuleBallot] = Field(default_factory=list)
    rules: list[ResourceRuleState] = Field(default_factory=list)
    seat_claims: list[SeatClaim] = Field(default_factory=list)
    boards: list[BoardEntry] = Field(default_factory=list)
    last_advanced_at_ms: int = Field(default=0, ge=0)
    next_sequence: int = Field(default=1, ge=1)

    @model_validator(mode="after")
    def actual_unique_records(self) -> "SocialState":
        ids = (
            [item.id for item in self.notices]
            + [item.id for item in self.invitations]
            + [item.id for item in self.invitation_responses]
            + [item.id for item in self.commitments]
            + [item.id for item in self.discussions]
            + [item.id for item in self.proposals]
            + [item.id for item in self.ballots]
            + [item.id for item in self.rules]
            + [item.id for item in self.seat_claims]
        )
        if len(ids) != len(set(ids)):
            raise ValueError("社会记录身份不能重复。")
        for rows, attributes in (
            (self.invitation_responses, ("invitation_id", "npc_id")),
            (self.commitments, ("invitation_id", "promisor_id")),
            (self.ballots, ("discussion_id", "npc_id")),
            (self.proposals, ("discussion_id", "proposer_id")),
        ):
            keys = [tuple(getattr(row, key) for key in attributes) for row in rows]
            if len(keys) != len(set(keys)):
                raise ValueError("不能重复参加声明、承诺、提案或选票。")
        active_npcs = [row.npc_id for row in self.seat_claims if row.status in {"queued", "using"}]
        if len(active_npcs) != len(set(active_npcs)):
            raise ValueError("同一人物不能有两个活跃座位申请。")
        resources = [item.resource_id for item in self.rules]
        if len(resources) != len(set(resources)):
            raise ValueError("首片同一资源不能重复激活规则。")
        return self

    def validate_references(
        self,
        *,
        event_id: str,
        npc_ids: set[str],
        facility_ids: set[str],
        source_ids: set[str],
        fact_sources: dict[str, str],
        fact_kinds: dict[str, str],
    ) -> None:
        """Authority validates the complete candidate after applying its facts."""
        permission: NoticePermission | None
        profile: MeetingProfile | None
        governance: ResourceGovernance | None

        def identities(items: list[str], allowed: set[str]) -> None:
            if len(items) != len(set(items)) or not set(items) <= allowed:
                raise ValueError("社会引用必须唯一且属于本事件的真实对象。")

        def facts(items: list[str]) -> None:
            identities(items, set(fact_sources))

        def authored(identity: str, source: str, kind: str) -> None:
            if fact_sources.get(identity) != source or fact_kinds.get(identity) != kind:
                raise ValueError("社会声明必须引用真实作者和相应类型的既有事实。")

        records = (
            [item.id for item in self.notices]
            + [item.id for item in self.invitations]
            + [item.id for item in self.invitation_responses]
            + [item.id for item in self.commitments]
            + [item.id for item in self.discussions]
            + [item.id for item in self.proposals]
            + [item.id for item in self.ballots]
            + [item.id for item in self.rules]
            + [item.id for item in self.seat_claims]
        )
        if any(not identity.startswith(event_id + ":") for identity in records):
            raise ValueError("社会记录不能跨事件。")
        invitations = {item.id: item for item in self.invitations}
        notices = {item.id: item for item in self.notices}
        discussions = {item.id: item for item in self.discussions}
        proposals = {item.id: item for item in self.proposals}
        rules = {item.id: item for item in self.rules}
        if self.policy is not None:
            for permission in self.policy.notices:
                identities([permission.source_id], source_ids)
                identities(permission.facility_ids, facility_ids)
            for profile in self.policy.meeting_profiles:
                identities(profile.facility_ids, facility_ids)
            for governance in self.policy.governance:
                identities([governance.resource_id], facility_ids)
                for members in (
                    governance.proposer_ids,
                    governance.voter_ids,
                    governance.user_ids,
                    [governance.owner_id],
                ):
                    identities(members, npc_ids)
        for notice in self.notices:
            identities([notice.source_id], source_ids)
            identities([notice.facility_id], facility_ids)
            subject = invitations.get(notice.subject_id)
            discussion = discussions.get(notice.subject_id)
            if (
                (notice.kind == "invitation" and subject is None)
                or (notice.kind == "resource_discussion" and discussion is None)
                or (notice.kind == "cancellation" and subject is None and discussion is None)
            ):
                raise ValueError("公告必须关联本事件中的相应机会。")
            if subject is not None and (
                subject.source_id != notice.source_id or subject.facility_id != notice.facility_id
            ):
                raise ValueError("公告的来源和地点必须与真实邀约一致。")
            if discussion is not None and discussion.resource_id != notice.facility_id:
                raise ValueError("议题公告必须送达相应真实资源。")
            if notice.status == "posted":
                if notice.published_fact_id is None or notice.published_at_ms is None:
                    raise ValueError("已张贴公告需要真实发布时间与事实。")
                kind = {
                    "invitation": "invitation_published",
                    "resource_discussion": "resource_discussion_published",
                    "cancellation": "social_opportunity_cancelled",
                }[notice.kind]
                authored(notice.published_fact_id, notice.source_id, kind)
        for invitation in self.invitations:
            identities(invitation.audience_ids, npc_ids)
            facts(invitation.evidence_ids)
            profile = (
                next(
                    (
                        item
                        for item in self.policy.meeting_profiles
                        if item.id == invitation.profile_id
                    ),
                    None,
                )
                if self.policy
                else None
            )
            permission = (
                next(
                    (
                        item
                        for item in self.policy.notices
                        if item.source_id == invitation.source_id
                    ),
                    None,
                )
                if self.policy
                else None
            )
            if (
                profile is None
                or permission is None
                or invitation.facility_id not in profile.facility_ids
                or invitation.facility_id not in permission.facility_ids
            ):
                raise ValueError("邀约必须保留模板中真实可执行的地点、来源和活动配置。")
            if (
                invitation.notice_id not in notices
                or notices[invitation.notice_id].subject_id != invitation.id
            ):
                raise ValueError("邀约必须关联实际的原公告。")
            if invitation.status in {"open", "active", "closed"} and any(
                value is None
                for value in (
                    invitation.response_deadline_at_ms,
                    invitation.starts_at_ms,
                    invitation.ends_at_ms,
                )
            ):
                raise ValueError("公开活动窗口必须来自实际张贴。")
        for response in self.invitation_responses:
            response_invitation = invitations.get(response.invitation_id)
            if (
                response_invitation is None
                or response.npc_id not in response_invitation.audience_ids
            ):
                raise ValueError("参加声明必须由本邀约的真实听众作出。")
            authored(response.fact_id, response.npc_id, "invitation_response")
        for commitment in self.commitments:
            commitment_invitation = invitations.get(commitment.invitation_id)
            if (
                commitment_invitation is None
                or commitment.promisor_id not in commitment_invitation.audience_ids
                or commitment.facility_id != commitment_invitation.facility_id
            ):
                raise ValueError("承诺必须属于本人获知的真实邀约和设施。")
            expected = [
                identity
                for identity in commitment_invitation.audience_ids
                if identity != commitment.promisor_id
            ] or [commitment_invitation.source_id]
            if commitment.beneficiary_ids != expected or not commitment.evidence_ids:
                raise ValueError("承诺的对象和原声明不能被改写。")
            facts(commitment.evidence_ids)
            authored(commitment.evidence_ids[0], commitment.promisor_id, "commitment_promised")
        for discussion in self.discussions:
            identities([discussion.resource_id], facility_ids)
            identities([discussion.owner_id], npc_ids)
            identities(discussion.proposer_ids, npc_ids)
            identities(discussion.voter_ids, npc_ids)
            facts(discussion.evidence_ids)
            governance = (
                next(
                    (
                        item
                        for item in self.policy.governance
                        if item.resource_id == discussion.resource_id
                    ),
                    None,
                )
                if self.policy
                else None
            )
            if governance is None or (
                discussion.owner_id,
                discussion.proposer_ids,
                discussion.voter_ids,
                discussion.governance_version,
            ) != (
                governance.owner_id,
                governance.proposer_ids,
                governance.voter_ids,
                governance.version,
            ):
                raise ValueError("资源协商不能改写模板的相关人权限和程序版本。")
            if (
                discussion.notice_id not in notices
                or notices[discussion.notice_id].subject_id != discussion.id
            ):
                raise ValueError("协商必须由实际送达议题建立。")
            if any(
                identity not in proposals or proposals[identity].discussion_id != discussion.id
                for identity in discussion.proposal_ids
            ):
                raise ValueError("协商只能引用自己的实际提案。")
            if (
                discussion.selected_proposal_id is not None
                and discussion.selected_proposal_id not in discussion.proposal_ids
            ):
                raise ValueError("程序候选必须属于当前协商。")
            if discussion.selection_fact_id is not None:
                authored(discussion.selection_fact_id, discussion.resource_id, "rule_vote_result")
        for item in self.proposals:
            discussion = discussions.get(item.discussion_id)
            if (
                discussion is None
                or item.proposer_id not in discussion.proposer_ids
                or item.id not in discussion.proposal_ids
            ):
                raise ValueError("方案必须由当前议题的实际提议人提出。")
            governance = (
                next(
                    (
                        row
                        for row in self.policy.governance
                        if row.resource_id == discussion.resource_id
                    ),
                    None,
                )
                if self.policy
                else None
            )
            if governance is None or item.turn_ms not in governance.turn_options_ms:
                raise ValueError("规则提议只能选择模板预先声明的有限可执行方案。")
            authored(item.fact_id, item.proposer_id, "rule_proposed")
        for ballot in self.ballots:
            discussion = discussions.get(ballot.discussion_id)
            if discussion is None or ballot.npc_id not in discussion.voter_ids:
                raise ValueError("选票必须由当前协商的实际投票人作出。")
            if ballot.proposal_id is not None and (
                ballot.proposal_id not in proposals
                or proposals[ballot.proposal_id].discussion_id != discussion.id
            ):
                raise ValueError("选票不能支持其他事件或议题的提案。")
            authored(ballot.fact_id, ballot.npc_id, "rule_ballot")
        for rule in self.rules:
            discussion = discussions.get(rule.discussion_id)
            candidate = proposals.get(rule.proposal_id)
            if (
                discussion is None
                or candidate is None
                or candidate.discussion_id != discussion.id
                or discussion.selected_proposal_id != candidate.id
                or rule.resource_id != discussion.resource_id
                or rule.authorized_by != discussion.owner_id
                or rule.turn_ms != candidate.turn_ms
            ):
                raise ValueError("生效规则必须来自当前实际候选与独立授权人。")
            facts(rule.evidence_ids)
            authored(rule.authorization_fact_id, rule.authorized_by, "rule_authorized")
        for claim in self.seat_claims:
            identities([claim.npc_id], npc_ids)
            identities([claim.resource_id], facility_ids)
            facts(claim.evidence_ids)
            claim_rule = rules.get(claim.rule_id) if claim.rule_id else None
            if claim.rule_id is not None and (
                claim_rule is None or claim_rule.resource_id != claim.resource_id
            ):
                raise ValueError("座位申请只能引用本资源的实际办法。")
            if claim.origin == "voluntary_request":
                if (
                    claim.sequence is None
                    or claim.requested_at_ms is None
                    or not claim.evidence_ids
                ):
                    raise ValueError("本人申请需要真实顺序、时间与证据。")
                authored(claim.evidence_ids[0], claim.npc_id, "seat_requested")
            elif claim.sequence is not None or claim.requested_at_ms is not None:
                raise ValueError("旧占位不能伪造一次新的本人申请。")
            if claim.status == "using" and (
                claim.started_at_ms is None
                or (claim_rule is not None and claim.expires_at_ms is None)
            ):
                raise ValueError("实际占位需要开始时间与相应期限。")
        for board in self.boards:
            identities([board.location_id], facility_ids | source_ids)
            facts([board.fact_id])


class OccupancyPatch(ValueModel):
    prop_id: Identifier
    occupants: list[Identifier]


class PhysicalIntentPatch(ValueModel):
    npc_id: Identifier
    kind: Literal["use", "wait"]
    target_id: Identifier | None = None
    status: Literal["active", "waiting", "completed"] = "active"
    started_at_ms: int = Field(ge=0)
    purpose: SeatPurpose = "facility_use"


class CourierRequest(ValueModel):
    notice_id: Identifier
    source_id: Identifier
    destination_id: Identifier
    departed_at_ms: int = Field(ge=0)
    speed: float = Field(gt=0, le=1000, allow_inf_nan=False)


class CourierProgress(ValueModel):
    x: Coordinate
    y: Coordinate
    picked_up: bool
    arrived: bool
    arrived_at_ms: int | None = Field(default=None, ge=0)
    listener_ids: list[Identifier] | None = None


class SocialDelta(ValueModel):
    state: SocialState
    occupancies: list[OccupancyPatch] = Field(default_factory=list)
    intents: list[PhysicalIntentPatch] = Field(default_factory=list)
    facts: list[FactProposal] = Field(default_factory=list)
    courier_requests: list[CourierRequest] = Field(default_factory=list)


class SocialAction(ValueModel):
    id: Text
    label: Text
    kind: Literal["social"] = "social"
    target_id: Identifier | None = None


class SocialChoiceView(ValueModel):
    observations: list[dict[str, object]] = Field(default_factory=list)
    actions: list[SocialAction] = Field(default_factory=list)
