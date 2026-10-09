"""Pure life proposals: the authority owns time, resources, facts and commits."""

from collections import defaultdict
from collections.abc import Sequence
from math import hypot, isfinite
from uuid import uuid4

from choice.life_types import (
    ActivitySpan,
    CareActionState,
    DrinkItem,
    ExposureZone,
    InventoryConsumption,
    LifeActionChoice,
    LifeChoiceView,
    LifeConfiguration,
    LifeDelta,
    LifeInterval,
    LifePublicView,
    LifeState,
    LocalExposure,
    NeedExperienceState,
    NeedKind,
    PlantDefinition,
    PlantObservation,
    PlantState,
    RestActionState,
    RestProfile,
    SeasonKind,
    SeatRelease,
    TransitionWeatherStep,
    WeatherObservation,
    WeatherProfile,
    WeatherState,
    WeatherTransitionState,
    plant_appearance,
    weather_kind,
)
from choice.models import EventState, NPCState
from choice.social_types import SeatClaim, SeatPurpose
from choice.traffic_types import MotionSpan
from choice.values import FactProposal


class LifeSystem:
    def __init__(
        self,
        policy: LifeConfiguration,
        *,
        interaction_radius: float = 70.0,
        observation_radius: float = 250.0,
    ) -> None:
        if not (
            isfinite(interaction_radius)
            and isfinite(observation_radius)
            and 0 < interaction_radius <= observation_radius
        ):
            raise ValueError("生活执行必须复用有限且有序的实际交互与观察范围。")
        self.policy = policy
        self.interaction_radius = interaction_radius
        self.observation_radius = observation_radius

    def validate_world(self, event: EventState) -> None:
        configuration = self.policy.weather
        namespace = event.event_id + ":"
        identities = []
        if configuration is not None:
            identities += [zone.id for zone in configuration.zones]
            identities += [source.id for source in configuration.sources]
            identities += [profile.id for profile in configuration.profiles]
        needs = self.policy.needs
        if needs is not None:
            identities += [profile.id for profile in needs.rest_profiles]
        ecology = self.policy.ecology
        if ecology is not None:
            identities += [plant.id for plant in ecology.plants]
        if not all(identity.startswith(namespace) for identity in identities):
            raise ValueError("生活配置必须使用本事件的独立命名空间。")
        if len(set(identities)) != len(identities):
            raise ValueError("不同生活配置实体不能共用身份。")
        entities = (
            {npc.id for npc in event.npcs}
            | {prop.id for prop in event.props}
            | {source.id for source in event.supply_sources}
            | {memory.id for npc in event.npcs for memory in npc.memories}
        )
        if entities & set(identities):
            raise ValueError("生活实体不能覆盖已有的人物、设施、来源或记忆身份。")
        facilities = {prop.id: prop for prop in event.props}
        if needs is not None:
            for profile in needs.rest_profiles:
                if not set(profile.facility_ids) <= facilities.keys():
                    raise ValueError("休息过程必须引用本事件已有的真实设施。")
            for npc in event.npcs:
                if not set(needs.enabled) <= npc.needs.keys():
                    raise ValueError("每个人物必须明确声明已启用生活需要的初值。")
        if ecology is not None:
            for definition in ecology.plants:
                facility = facilities.get(definition.facility_id)
                if facility is None or facility.capacity != 1:
                    raise ValueError("首片植物必须依附本事件已有、初始容量为一的真实设施。")
        if configuration is None:
            return
        zones = {zone.id: zone for zone in configuration.zones}
        for zone in configuration.zones:
            if zone.max_x > event.width or zone.max_y > event.height:
                raise ValueError("生活曝光区域超出场景范围。")
        for shelter in configuration.shelters:
            facility = facilities.get(shelter.facility_id)
            if facility is None:
                raise ValueError("遮蔽配置引用了不存在的设施。")
            zone = zones[shelter.zone_id]
            radius = self.interaction_radius
            if not (
                zone.min_x <= facility.x - radius
                and facility.x + radius < zone.max_x
                and zone.min_y <= facility.y - radius
                and facility.y + radius < zone.max_y
            ):
                raise ValueError("遮蔽设施的实际交互区域必须完整落在遮蔽区域内。")

    def zone_at(self, x: float, y: float) -> ExposureZone | None:
        configuration = self.policy.weather
        if configuration is None:
            return None
        return next((zone for zone in configuration.zones if zone.contains(x, y)), None)

    def activity_spans(self, motions: Sequence[MotionSpan]) -> list[ActivitySpan]:
        """Split actual motion at exposure boundaries; never invent a trajectory."""
        zones = self.policy.weather.zones if self.policy.weather is not None else []
        result = []
        for motion in motions:
            if motion.actor_kind != "npc":
                continue
            duration = motion.ended_at_ms - motion.started_at_ms
            if duration <= 0:
                raise ValueError("生活系统只接受具有正持续时间的真实运动段。")
            dx, dy = motion.end_x - motion.start_x, motion.end_y - motion.start_y
            fractions = {0.0, 1.0}
            for zone in zones:
                if dx:
                    for boundary in (zone.min_x, zone.max_x):
                        fraction = (boundary - motion.start_x) / dx
                        if 0 < fraction < 1:
                            fractions.add(fraction)
                if dy:
                    for boundary in (zone.min_y, zone.max_y):
                        fraction = (boundary - motion.start_y) / dy
                        if 0 < fraction < 1:
                            fractions.add(fraction)
            times = sorted(
                {motion.started_at_ms + round(duration * fraction) for fraction in fractions}
            )
            for started, ended in zip(times, times[1:], strict=False):
                middle = ((started + ended) / 2 - motion.started_at_ms) / duration
                sampled_zone = self.zone_at(
                    motion.start_x + middle * dx, motion.start_y + middle * dy
                )
                result.append(
                    ActivitySpan(
                        npc_id=motion.actor_id,
                        started_at_ms=started,
                        ended_at_ms=ended,
                        kind="move" if motion.moving else "wait",
                        exposure_zone_id=sampled_zone.id if sampled_zone is not None else None,
                    )
                )
        return result

    def decorate_activities(
        self,
        event: EventState,
        state: LifeState,
        spans: Sequence[ActivitySpan],
        claims: Sequence[SeatClaim],
    ) -> list[ActivitySpan]:
        """Use actual granted claims before lease expiry is applied by the authority."""
        active = {item.npc_id: item for item in state.rest_actions if item.status == "active"}
        active_care = {item.npc_id: item for item in state.care_actions if item.status == "active"}
        granted = {item.id: item for item in claims if item.status == "using"}
        result = []
        for span in spans:
            action: RestActionState | CareActionState | None = active.get(
                span.npc_id
            ) or active_care.get(span.npc_id)
            claim = granted.get(action.occupancy_claim_id) if action is not None else None
            purpose: SeatPurpose = "watering" if isinstance(action, CareActionState) else "rest"
            if (
                action is None
                or claim is None
                or claim.purpose != purpose
                or claim.npc_id != action.npc_id
                or claim.resource_id != action.facility_id
                or span.kind == "move"
                or not self._is_physical(event, action.npc_id, action.facility_id, purpose)
            ):
                result.append(span)
                continue
            end = min(span.ended_at_ms, action.ends_at_ms)
            if claim.expires_at_ms is not None:
                end = min(end, claim.expires_at_ms)
            start = max(span.started_at_ms, action.started_at_ms)
            if start >= end:
                result.append(span)
                continue
            if span.started_at_ms < start:
                result.append(span.model_copy(update={"ended_at_ms": start}))
            result.append(
                span.model_copy(
                    update={
                        "started_at_ms": start,
                        "ended_at_ms": end,
                        "kind": "watering" if purpose == "watering" else "rest",
                        "facility_id": action.facility_id,
                        "occupancy_claim_id": action.occupancy_claim_id,
                    }
                )
            )
            if end < span.ended_at_ms:
                result.append(span.model_copy(update={"started_at_ms": end}))
        return result

    def _exposure(self, npc: NPCState, weather: WeatherState) -> LocalExposure:
        zone = self.zone_at(npc.x, npc.y)
        kind = zone.exposure if zone is not None else "outdoor"
        return LocalExposure(
            npc_id=npc.id,
            zone_id=zone.id if zone is not None else None,
            exposure=kind,
            rain_exposed=kind == "outdoor" and weather.rain > 0,
            sky_visible=zone.sky_visible if zone is not None else True,
        )

    @staticmethod
    def _band(weather: WeatherState, exposure: LocalExposure) -> str | None:
        if exposure.sky_visible:
            warmth = int(weather.warmth * 4) if exposure.exposure != "indoor" else "hidden"
            return f"{weather.kind}:{int(weather.cloud * 4)}:{int(weather.rain * 4)}:{warmth}"
        if exposure.rain_exposed:
            return f"felt-rain:{int(weather.rain * 4)}:{int(weather.warmth * 4)}"
        return None

    @staticmethod
    def _fact(
        event: EventState,
        *,
        kind: str,
        text: str,
        source: str,
        witnesses: list[str],
        time_ms: int,
        evidence_ids: list[str],
        actor_ids: list[str] | None = None,
        public: bool = True,
        x: float = 0.0,
        y: float = 0.0,
    ) -> FactProposal:
        return FactProposal(
            id=f"{event.event_id}:{uuid4().hex}",
            kind=kind,
            text=text,
            source=source,
            actor_ids=actor_ids or [],
            x=x,
            y=y,
            listener_ids=witnesses,
            public=public,
            evidence_ids=list(dict.fromkeys(evidence_ids)),
            time_ms=time_ms,
        )

    def initialize(self, event: EventState) -> LifeDelta:
        self._live(event)
        self.validate_world(event)
        needs = self.policy.needs
        experiences = (
            []
            if needs is None
            else [
                NeedExperienceState(
                    npc_id=npc.id,
                    bands={
                        need: int(npc.needs[need] / needs.experience_band_size)
                        for need in needs.enabled
                    },
                )
                for npc in event.npcs
            ]
        )
        base = LifeState(
            last_advanced_at_ms=event.simulation_time_ms,
            need_experiences=experiences,
        )
        configuration = self.policy.weather
        if configuration is None:
            return self._initialize_plants(event, base)
        initial = configuration.initial
        weather = WeatherState(**initial.model_dump())
        exposures = [self._exposure(npc, weather) for npc in event.npcs]
        witnesses = [item.npc_id for item in exposures if item.sky_visible or item.rain_exposed]
        description = {"clear": "晴天", "cloudy": "多云", "light_rain": "小雨"}[weather.kind]
        fact = self._fact(
            event,
            kind="initial_weather",
            text=f"本地当前的普通天气是{description}。",
            source=weather.source_id,
            witnesses=witnesses,
            time_ms=event.simulation_time_ms,
            evidence_ids=[],
        )
        exposures = [
            item.model_copy(
                update={
                    "observed_weather_band": self._band(weather, item),
                    "evidence_ids": [fact.id] if item.npc_id in witnesses else [],
                }
            )
            for item in exposures
        ]
        state = LifeState(
            weather_sources=list(configuration.sources),
            weather=weather.model_copy(update={"evidence_ids": [fact.id]}),
            local_exposures=exposures,
            last_advanced_at_ms=event.simulation_time_ms,
            need_experiences=experiences,
        )
        plants = self._initialize_plants(event, state)
        return LifeDelta(state=plants.state, facts=[fact, *plants.facts])

    def _initialize_plants(self, event: EventState, state: LifeState) -> LifeDelta:
        ecology = self.policy.ecology
        if ecology is None:
            return LifeDelta(state=state)
        time = event.content_config.get("time_of_day")
        seasons: dict[str, SeasonKind] = {"春": "春", "夏": "夏", "秋": "秋", "冬": "冬"}
        if not isinstance(time, dict) or time.get("season") not in seasons:
            raise ValueError("植物必须复用模板已有的明确季节，不能建立隐式季节时钟。")
        season = seasons[time["season"]]
        plants: list[PlantState] = []
        facts: list[FactProposal] = []
        observations: list[PlantObservation] = []
        facilities = {prop.id: prop for prop in event.props}
        for definition in ecology.plants:
            facility = facilities[definition.facility_id]
            witnesses = self._nearby(event, facility.x, facility.y)
            appearance = plant_appearance(definition.initial_moisture)
            fact = self._fact(
                event,
                kind="initial_plant",
                text=f"{facility.name}的植物当前呈现{self._plant_text(appearance)}。",
                source=facility.id,
                witnesses=witnesses,
                time_ms=event.simulation_time_ms,
                evidence_ids=[],
                x=facility.x,
                y=facility.y,
            )
            facts.append(fact)
            plants.append(
                PlantState(
                    id=definition.id,
                    facility_id=definition.facility_id,
                    moisture=definition.initial_moisture,
                    appearance=appearance,
                    last_advanced_at_ms=event.simulation_time_ms,
                    evidence_ids=[fact.id],
                )
            )
            observations.extend(
                PlantObservation(
                    npc_id=npc_id,
                    plant_id=definition.id,
                    facility_id=definition.facility_id,
                    appearance=appearance,
                    evidence_ids=[fact.id],
                )
                for npc_id in witnesses
            )
        return LifeDelta(
            state=state.model_copy(
                update={
                    "season": season,
                    "plants": plants,
                    "plant_observations": observations,
                }
            ),
            facts=facts,
        )

    @staticmethod
    def _plant_text(appearance: str) -> str:
        return {"dry": "偏干的土壤", "balanced": "湿润适中的土壤", "wet": "较湿的土壤"}[appearance]

    def _nearby(self, event: EventState, x: float, y: float) -> list[str]:
        target_zone = self.zone_at(x, y)
        return [
            npc.id
            for npc in event.npcs
            if hypot(npc.x - x, npc.y - y) <= self.observation_radius
            and self._visible_between(self.zone_at(npc.x, npc.y), target_zone)
        ]

    @staticmethod
    def _visible_between(observer: ExposureZone | None, target: ExposureZone | None) -> bool:
        for enclosed, other in ((observer, target), (target, observer)):
            if (
                enclosed is not None
                and enclosed.exposure == "indoor"
                and not enclosed.sky_visible
                and (other is None or enclosed.id != other.id)
            ):
                return False
        return True

    def validate_rest_request(
        self,
        event: EventState,
        state: LifeState,
        npc_id: str,
        facility_id: str,
    ) -> RestProfile:
        self._live(event)
        needs = self.policy.needs
        if needs is None or not event.supports("rest"):
            raise ValueError("本事件没有可执行的自主休息能力。")
        npc = next((item for item in event.npcs if item.id == npc_id), None)
        facility = next((item for item in event.props if item.id == facility_id), None)
        profile = next(
            (item for item in needs.rest_profiles if facility_id in item.facility_ids),
            None,
        )
        if npc is None or facility is None or profile is None:
            raise ValueError("休息只能使用本事件人物与模板声明的真实设施。")
        if hypot(npc.x - facility.x, npc.y - facility.y) > self.interaction_radius:
            raise ValueError("本人必须实际到达休息设施，不能在远处恢复疲劳。")
        if any(
            item.npc_id == npc_id and item.status == "active" for item in state.rest_actions
        ) or any(item.npc_id == npc_id and item.status == "active" for item in state.care_actions):
            raise ValueError("本人已有实际休息，不能重复申请或重置进度。")
        return profile

    def start_rest(self, event: EventState, state: LifeState, claim: SeatClaim) -> LifeDelta:
        existing = next(
            (item for item in state.rest_actions if item.occupancy_claim_id == claim.id),
            None,
        )
        if existing is not None:
            return LifeDelta(state=state)
        profile = self.validate_rest_request(event, state, claim.npc_id, claim.resource_id)
        npc = next(item for item in event.npcs if item.id == claim.npc_id)
        facility = next(item for item in event.props if item.id == claim.resource_id)
        if (
            claim.status != "using"
            or claim.purpose != "rest"
            or claim.started_at_ms != event.simulation_time_ms
            or npc.id not in facility.occupants
            or npc.intent is None
            or npc.intent.kind != "use"
            or npc.intent.target_id != facility.id
            or npc.intent.purpose != "rest"
            or claim not in event.social.seat_claims
        ):
            raise ValueError("只有共享分配器当前实际授予的休息占位才能开始恢复。")
        fact = self._fact(
            event,
            kind="rest_started",
            text=f"{npc.name}实际开始在{facility.name}休息。",
            source=facility.id,
            actor_ids=[npc.id],
            witnesses=self._nearby(event, npc.x, npc.y),
            time_ms=event.simulation_time_ms,
            evidence_ids=list(claim.evidence_ids),
            x=npc.x,
            y=npc.y,
        )
        action = RestActionState(
            id=f"{event.event_id}:{uuid4().hex}",
            npc_id=npc.id,
            facility_id=facility.id,
            profile_id=profile.id,
            occupancy_claim_id=claim.id,
            started_at_ms=event.simulation_time_ms,
            ends_at_ms=event.simulation_time_ms + profile.duration_ms,
            duration_ms=profile.duration_ms,
            evidence_ids=[fact.id],
        )
        return LifeDelta(
            state=state.model_copy(update={"rest_actions": [*state.rest_actions, action]}),
            facts=[fact],
        )

    def _rest_is_physical(self, event: EventState, action: RestActionState) -> bool:
        return self._is_physical(event, action.npc_id, action.facility_id, "rest")

    @staticmethod
    def _claim_expired(event: EventState, claim_id: str, ended_at_ms: int) -> bool:
        claim = next((item for item in event.social.seat_claims if item.id == claim_id), None)
        return bool(
            claim is not None
            and claim.expires_at_ms is not None
            and claim.expires_at_ms <= ended_at_ms
        )

    def _is_physical(
        self,
        event: EventState,
        npc_id: str,
        facility_id: str,
        purpose: SeatPurpose,
    ) -> bool:
        npc = next((item for item in event.npcs if item.id == npc_id), None)
        facility = next((item for item in event.props if item.id == facility_id), None)
        return bool(
            npc is not None
            and facility is not None
            and npc.id in facility.occupants
            and hypot(npc.x - facility.x, npc.y - facility.y) <= self.interaction_radius
            and npc.intent is not None
            and npc.intent.kind == "use"
            and npc.intent.target_id == facility.id
            and npc.intent.purpose == purpose
        )

    def end_rest(
        self,
        event: EventState,
        state: LifeState,
        npc_id: str,
        action_id: str,
        *,
        voluntary: bool = True,
        reason: str = "本人自主结束实际休息。",
        time_ms: int | None = None,
        completed: bool = False,
    ) -> LifeDelta:
        self._live(event)
        action = next((item for item in state.rest_actions if item.id == action_id), None)
        if action is None or action.npc_id != npc_id or action.status != "active":
            raise ValueError("本人没有这个仍在执行的休息过程。")
        ended = event.simulation_time_ms if time_ms is None else time_ms
        if not action.started_at_ms <= ended <= event.simulation_time_ms:
            raise ValueError("休息结束时刻必须属于已经真实发生的区间。")
        npc = next(item for item in event.npcs if item.id == npc_id)
        listeners = (
            self._nearby(event, npc.x, npc.y) if ended == event.simulation_time_ms else [npc_id]
        )
        fact = self._fact(
            event,
            kind="rest_completed" if completed else "rest_interrupted",
            text=f"{npc.name}的本次实际休息结束。{reason}",
            source=action.facility_id,
            actor_ids=[npc_id],
            witnesses=listeners,
            time_ms=ended,
            evidence_ids=list(action.evidence_ids),
            x=npc.x,
            y=npc.y,
        )
        terminal = action.model_copy(
            update={
                "status": "completed" if completed else "interrupted",
                "ended_at_ms": ended,
                "evidence_ids": [*action.evidence_ids, fact.id],
            }
        )
        releases = (
            [
                SeatRelease(
                    npc_id=npc_id,
                    facility_id=action.facility_id,
                    occupancy_claim_id=action.occupancy_claim_id,
                    reason=reason,
                    time_ms=ended,
                    voluntary=voluntary,
                )
            ]
            if (
                self._rest_is_physical(event, action)
                and not self._claim_expired(event, action.occupancy_claim_id, ended)
            )
            else []
        )
        return LifeDelta(
            state=state.model_copy(
                update={
                    "rest_actions": [
                        terminal if item.id == action.id else item for item in state.rest_actions
                    ]
                }
            ),
            facts=[fact],
            seat_releases=releases,
        )

    def consume_drink(
        self,
        event: EventState,
        state: LifeState,
        npc_id: str,
        facility_id: str,
        *,
        item: DrinkItem = "tea",
    ) -> LifeDelta:
        self._live(event)
        needs = self.policy.needs
        if needs is None or "thirst" not in needs.enabled or not event.supports("use"):
            raise ValueError("本事件没有配置可执行的实际饮用需要。")
        if item not in {"tea", "water"}:
            raise ValueError("饮用只能取用菜单明确声明的现场茶或水。")
        npc = next((record for record in event.npcs if record.id == npc_id), None)
        facility = next((record for record in event.props if record.id == facility_id), None)
        if (
            npc is None
            or facility is None
            or hypot(npc.x - facility.x, npc.y - facility.y) > self.interaction_radius
        ):
            raise ValueError("饮用人必须实际到达本事件已有的饮用设施。")
        kind: DrinkItem = "tea" if item == "tea" else "water"
        quantity = facility.inventory.get(kind, 0)
        if quantity < 1:
            raise ValueError("现场已没有所选饮品，不能消费或改善需要。")
        relief = needs.drink_tea_relief if kind == "tea" else needs.drink_water_relief
        values: dict[str, dict[NeedKind, float]] = {
            npc.id: {
                need: max(0.0, npc.needs[need] - relief) if need == "thirst" else npc.needs[need]
                for need in needs.enabled
            }
        }
        description = "茶" if kind == "tea" else "水"
        fact = self._fact(
            event,
            kind="drink_consumed",
            text=f"{npc.name}从{facility.name}实际饮用了一份{description}。",
            source=facility.id,
            actor_ids=[npc.id],
            witnesses=self._nearby(event, npc.x, npc.y),
            time_ms=event.simulation_time_ms,
            evidence_ids=[],
            x=npc.x,
            y=npc.y,
        )
        body = self._observe_needs(event, state, values)
        return LifeDelta(
            state=body.state,
            needs_updates=values,
            facts=[fact, *body.facts],
            inventory_consumptions=[
                InventoryConsumption(
                    prop_id=facility.id,
                    item=kind,
                    expected_version=facility.version,
                    expected_quantity=quantity,
                    fact_id=fact.id,
                )
            ],
        )

    def validate_care_request(
        self,
        event: EventState,
        state: LifeState,
        npc_id: str,
        plant_id: str,
    ) -> PlantDefinition:
        self._live(event)
        ecology = self.policy.ecology
        if ecology is None or not event.supports("water_plant"):
            raise ValueError("本事件没有可执行的共享植物照料能力。")
        definition = next((item for item in ecology.plants if item.id == plant_id), None)
        npc = next((item for item in event.npcs if item.id == npc_id), None)
        if definition is None or npc is None:
            raise ValueError("照料必须引用本事件已有的人物与植物。")
        facility = next(item for item in event.props if item.id == definition.facility_id)
        observation = next(
            (
                item
                for item in state.plant_observations
                if item.npc_id == npc_id and item.plant_id == plant_id
            ),
            None,
        )
        if (
            observation is None
            or not set(observation.evidence_ids) & set(npc.known_fact_ids)
            or hypot(npc.x - facility.x, npc.y - facility.y) > self.interaction_radius
        ):
            raise ValueError("本人必须已经实际得知植物并到达照料设施。")
        if any(
            item.status == "active" and (item.plant_id == plant_id or item.npc_id == npc_id)
            for item in state.care_actions
        ) or any(item.status == "active" and item.npc_id == npc_id for item in state.rest_actions):
            raise ValueError("人物或植物已有实际占位过程，不能重入照料或借同一工具。")
        if facility.inventory.get("water", 0) < 1 or facility.inventory.get("watering_can", 0) < 1:
            raise ValueError("照料设施必须实际有一份水和现场浇水工具。")
        return definition

    def start_care(self, event: EventState, state: LifeState, claim: SeatClaim) -> LifeDelta:
        existing = next(
            (item for item in state.care_actions if item.occupancy_claim_id == claim.id), None
        )
        if existing is not None:
            return LifeDelta(state=state)
        ecology = self.policy.ecology
        definition = (
            next((item for item in ecology.plants if item.facility_id == claim.resource_id), None)
            if ecology is not None
            else None
        )
        if definition is None:
            raise ValueError("本次照料占位没有引用已有植物设施。")
        self.validate_care_request(event, state, claim.npc_id, definition.id)
        if (
            claim.status != "using"
            or claim.purpose != "watering"
            or claim.started_at_ms != event.simulation_time_ms
            or not self._is_physical(event, claim.npc_id, claim.resource_id, "watering")
            or claim not in event.social.seat_claims
        ):
            raise ValueError("只有共享分配器当前实际授予的照料占位才能取水。")
        npc = next(item for item in event.npcs if item.id == claim.npc_id)
        facility = next(item for item in event.props if item.id == claim.resource_id)
        consumed = self._fact(
            event,
            kind="watering_water_consumed",
            text=f"{npc.name}从{facility.name}实际取出一份水用于本次浇灌。",
            source=facility.id,
            actor_ids=[npc.id],
            witnesses=self._nearby(event, npc.x, npc.y),
            time_ms=event.simulation_time_ms,
            evidence_ids=list(claim.evidence_ids),
            x=npc.x,
            y=npc.y,
        )
        started = self._fact(
            event,
            kind="care_started",
            text=f"{npc.name}实际开始照料{facility.name}的植物。",
            source=facility.id,
            actor_ids=[npc.id],
            witnesses=self._nearby(event, npc.x, npc.y),
            time_ms=event.simulation_time_ms,
            evidence_ids=[consumed.id],
            x=npc.x,
            y=npc.y,
        )
        action = CareActionState(
            id=f"{event.event_id}:{uuid4().hex}",
            npc_id=npc.id,
            plant_id=definition.id,
            facility_id=facility.id,
            occupancy_claim_id=claim.id,
            consumption_fact_id=consumed.id,
            started_at_ms=event.simulation_time_ms,
            ends_at_ms=event.simulation_time_ms + definition.care_duration_ms,
            duration_ms=definition.care_duration_ms,
            evidence_ids=[consumed.id, started.id],
        )
        return LifeDelta(
            state=state.model_copy(update={"care_actions": [*state.care_actions, action]}),
            facts=[consumed, started],
            inventory_consumptions=[
                InventoryConsumption(
                    prop_id=facility.id,
                    item="water",
                    expected_version=facility.version,
                    expected_quantity=facility.inventory["water"],
                    fact_id=consumed.id,
                )
            ],
        )

    def _care_is_physical(self, event: EventState, action: CareActionState) -> bool:
        return self._is_physical(event, action.npc_id, action.facility_id, "watering")

    def end_care(
        self,
        event: EventState,
        state: LifeState,
        npc_id: str,
        action_id: str,
        *,
        voluntary: bool = True,
        reason: str = "本人自主停止本次实际照料。",
        time_ms: int | None = None,
        completed: bool = False,
    ) -> LifeDelta:
        self._live(event)
        action = next((item for item in state.care_actions if item.id == action_id), None)
        if action is None or action.npc_id != npc_id or action.status != "active":
            raise ValueError("本人没有这个仍在执行的照料过程。")
        ended = event.simulation_time_ms if time_ms is None else time_ms
        if not action.started_at_ms <= ended <= event.simulation_time_ms:
            raise ValueError("照料结束时刻必须属于已经真实发生的区间。")
        npc = next(item for item in event.npcs if item.id == npc_id)
        listeners = (
            self._nearby(event, npc.x, npc.y) if ended == event.simulation_time_ms else [npc_id]
        )
        fact = self._fact(
            event,
            kind="care_completed" if completed else "care_interrupted",
            text=f"{npc.name}的本次实际照料结束。{reason}",
            source=action.facility_id,
            actor_ids=[npc_id],
            witnesses=listeners,
            time_ms=ended,
            evidence_ids=list(action.evidence_ids),
            x=npc.x,
            y=npc.y,
        )
        terminal = action.model_copy(
            update={
                "status": "completed" if completed else "interrupted",
                "ended_at_ms": ended,
                "evidence_ids": [*action.evidence_ids, fact.id],
            }
        )
        releases = (
            [
                SeatRelease(
                    npc_id=npc_id,
                    facility_id=action.facility_id,
                    occupancy_claim_id=action.occupancy_claim_id,
                    reason=reason,
                    time_ms=ended,
                    voluntary=voluntary,
                )
            ]
            if (
                self._care_is_physical(event, action)
                and not self._claim_expired(event, action.occupancy_claim_id, ended)
            )
            else []
        )
        return LifeDelta(
            state=state.model_copy(
                update={
                    "care_actions": [
                        terminal if item.id == action.id else item for item in state.care_actions
                    ]
                }
            ),
            facts=[fact],
            seat_releases=releases,
        )

    def execute(
        self,
        event: EventState,
        state: LifeState,
        npc_id: str,
        code: str,
    ) -> LifeDelta:
        """Seat requests are admitted by the shared allocator before start_rest is called."""
        prefix, separator, target = code.partition(":")
        if not separator:
            raise ValueError("生活动作必须使用程序提供的完整代码。")
        if prefix in {"drink", "drink_water"}:
            return self.consume_drink(
                event,
                state,
                npc_id,
                target,
                item="tea" if prefix == "drink" else "water",
            )
        if prefix == "end_rest":
            return self.end_rest(event, state, npc_id, target)
        if prefix == "continue_rest":
            action = next((item for item in state.rest_actions if item.id == target), None)
            if (
                action is None
                or action.npc_id != npc_id
                or action.status != "active"
                or not self._rest_is_physical(event, action)
            ):
                raise ValueError("只能继续本人实际占位且尚未结束的原休息。")
            return LifeDelta(state=state)
        if prefix == "stop_care":
            return self.end_care(event, state, npc_id, target)
        if prefix == "continue_care":
            care = next((item for item in state.care_actions if item.id == target), None)
            if (
                care is None
                or care.npc_id != npc_id
                or care.status != "active"
                or not self._care_is_physical(event, care)
            ):
                raise ValueError("只能继续本人实际占位且尚未结束的原照料，不再次取水。")
            return LifeDelta(state=state)
        raise ValueError("本生活模块不执行未声明动作；休息申请必须先经过唯一占位分配器。")

    @staticmethod
    def _live(event: EventState) -> None:
        if event.outcome == "failure" or event.simulation_mode == "stopped":
            raise ValueError("失败归档的生活状态不能继续推进或改变。")

    def validate_weather_step(
        self, event: EventState, state: LifeState, step: TransitionWeatherStep
    ) -> WeatherProfile:
        self._live(event)
        configuration = self.policy.weather
        if configuration is None or state.weather is None:
            raise ValueError("本事件未启用已有来源的天气过渡。")
        source = next((item for item in configuration.sources if item.id == step.source_id), None)
        profile = next(
            (item for item in configuration.profiles if item.id == step.profile_id), None
        )
        if source is None or profile is None or profile.id not in source.allowed_profile_ids:
            raise ValueError("天气过渡必须引用本事件已有的合理来源与许可过程。")
        if state.transition is not None and state.transition.status in {"scheduled", "active"}:
            raise ValueError("已有天气过程尚未完成，不能覆盖或瞬变。")
        if profile.from_kind != state.weather.kind:
            raise ValueError("天气过渡的实际起态与模板许可过程不符。")
        return profile

    def admit_weather(
        self,
        event: EventState,
        state: LifeState,
        step: TransitionWeatherStep,
        *,
        request_id: str,
    ) -> LifeDelta:
        profile = self.validate_weather_step(event, state, step)
        weather = state.weather
        assert weather is not None
        witnesses = [npc.id for npc in event.npcs if self._exposure(npc, weather).sky_visible]
        fact = self._fact(
            event,
            kind="weather_precursor",
            text="本地云层正逐渐变化，普通天气过程正在酝酿。",
            source=step.source_id,
            witnesses=witnesses,
            time_ms=event.simulation_time_ms,
            evidence_ids=list(weather.evidence_ids),
        )
        starts = event.simulation_time_ms + profile.precursor_ms
        transition = WeatherTransitionState(
            id=f"{event.event_id}:{uuid4().hex}",
            request_id=request_id,
            source_id=step.source_id,
            profile_id=profile.id,
            from_kind=profile.from_kind,
            to_kind=profile.to_kind,
            origin_cloud=weather.cloud,
            origin_rain=weather.rain,
            origin_warmth=weather.warmth,
            target_cloud=profile.target_cloud,
            target_rain=profile.target_rain,
            target_warmth=profile.target_warmth,
            scheduled_at_ms=event.simulation_time_ms,
            starts_at_ms=starts,
            ends_at_ms=starts + profile.duration_ms,
            duration_ms=profile.duration_ms,
            evidence_ids=[fact.id],
        )
        return LifeDelta(state=state.model_copy(update={"transition": transition}), facts=[fact])

    def cancel_weather(
        self,
        event: EventState,
        state: LifeState,
        request_id: str,
    ) -> LifeDelta:
        self._live(event)
        transition = state.transition
        if (
            transition is None
            or transition.request_id != request_id
            or transition.status != "scheduled"
        ):
            # A started natural source keeps its original legal endpoint.
            return LifeDelta(state=state)
        weather = state.weather
        assert weather is not None
        witnesses = [npc.id for npc in event.npcs if self._exposure(npc, weather).sky_visible]
        fact = self._fact(
            event,
            kind="weather_cancelled",
            text="尚未开始的天气安排已撤回，当前天气保持原有条件。",
            source=transition.source_id,
            witnesses=witnesses,
            time_ms=event.simulation_time_ms,
            evidence_ids=list(transition.evidence_ids),
        )
        return LifeDelta(
            state=state.model_copy(
                update={
                    "transition": transition.model_copy(
                        update={
                            "status": "cancelled",
                            "evidence_ids": [*transition.evidence_ids, fact.id],
                        }
                    )
                }
            ),
            facts=[fact],
        )

    def _validate_interval(
        self, event: EventState, state: LifeState, interval: LifeInterval
    ) -> None:
        self._live(event)
        if (interval.event_id, interval.epoch) != (event.event_id, event.epoch):
            raise ValueError("生活推进对应的事件身份或生命周期已失效。")
        if (
            interval.started_at_ms != state.last_advanced_at_ms
            or interval.ended_at_ms != event.simulation_time_ms
        ):
            raise ValueError("生活推进必须连续且匹配权威时钟，不能重复或补算旧区间。")
        if interval.started_at_ms == interval.ended_at_ms:
            return
        spans: dict[str, list[ActivitySpan]] = defaultdict(list)
        facilities = {prop.id for prop in event.props}
        zones = {zone.id for zone in self.policy.weather.zones} if self.policy.weather else set()
        for span in interval.activity_spans:
            if span.facility_id is not None and span.facility_id not in facilities:
                raise ValueError("真实活动分段引用了不存在的设施。")
            if span.exposure_zone_id is not None and span.exposure_zone_id not in zones:
                raise ValueError("真实活动分段引用了不存在的曝光区域。")
            if span.kind == "rest":
                action = next(
                    (
                        item
                        for item in state.rest_actions
                        if item.npc_id == span.npc_id
                        and item.status == "active"
                        and item.occupancy_claim_id == span.occupancy_claim_id
                        and item.facility_id == span.facility_id
                    ),
                    None,
                )
                if (
                    action is None
                    or span.started_at_ms < action.started_at_ms
                    or span.ended_at_ms > action.ends_at_ms
                ):
                    raise ValueError("休息活动分段必须引用已经开始且仍有时段的真实过程。")
            if span.kind == "watering":
                care = next(
                    (
                        item
                        for item in state.care_actions
                        if item.npc_id == span.npc_id
                        and item.status == "active"
                        and item.occupancy_claim_id == span.occupancy_claim_id
                        and item.facility_id == span.facility_id
                    ),
                    None,
                )
                if (
                    care is None
                    or span.started_at_ms < care.started_at_ms
                    or span.ended_at_ms > care.ends_at_ms
                ):
                    raise ValueError("照料分段必须引用已经取水且仍有时段的真实过程。")
            spans[span.npc_id].append(span)
        if set(spans) != {npc.id for npc in event.npcs}:
            raise ValueError("生活推进必须覆盖全部人物的实际活动，不得猜测或混入外人。")
        for records in spans.values():
            cursor = interval.started_at_ms
            for span in sorted(records, key=lambda item: item.started_at_ms):
                if span.started_at_ms != cursor:
                    raise ValueError("同人物的真实活动分段不能重叠或遗漏时间。")
                cursor = span.ended_at_ms
            if cursor != interval.ended_at_ms:
                raise ValueError("真实活动分段没有覆盖本次实际推进。")

    def _witnesses_at(self, event: EventState, interval: LifeInterval, time_ms: int) -> list[str]:
        configuration = self.policy.weather
        if configuration is None:
            return []
        zones = {zone.id: zone for zone in configuration.zones}
        if time_ms == interval.ended_at_ms:
            return [
                npc.id
                for npc in event.npcs
                if (zone := self.zone_at(npc.x, npc.y)) is None or zone.sky_visible
            ]
        witnesses = []
        for span in interval.activity_spans:
            if span.started_at_ms <= time_ms < span.ended_at_ms:
                zone = zones.get(span.exposure_zone_id) if span.exposure_zone_id else None
                if zone is None or zone.sky_visible:
                    witnesses.append(span.npc_id)
        return list(dict.fromkeys(witnesses))

    @staticmethod
    def _weather_at(
        state: LifeState,
        interval: LifeInterval,
        time_ms: float,
    ) -> tuple[float, float]:
        weather, transition = state.weather, state.transition
        if weather is None:
            return 0.0, 0.0
        if transition is None or transition.status not in {"scheduled", "active"}:
            return weather.rain, weather.warmth
        elapsed = min(
            transition.duration_ms,
            transition.elapsed_ms
            + max(
                0,
                time_ms - max(interval.started_at_ms, transition.starts_at_ms),
            ),
        )
        fraction = elapsed / transition.duration_ms
        return (
            transition.origin_rain + fraction * (transition.target_rain - transition.origin_rain),
            transition.origin_warmth
            + fraction * (transition.target_warmth - transition.origin_warmth),
        )

    def _weather_averages(
        self,
        state: LifeState,
        interval: LifeInterval,
        started_at_ms: int,
        ended_at_ms: int,
        comfortable: float,
    ) -> tuple[float, float]:
        cuts = {started_at_ms, ended_at_ms}
        transition = state.transition
        if transition is not None and transition.status in {"scheduled", "active"}:
            for boundary in (transition.starts_at_ms, transition.ends_at_ms):
                if started_at_ms < boundary < ended_at_ms:
                    cuts.add(boundary)
        rain_integral, warmth_integral = 0.0, 0.0
        times = sorted(cuts)
        for start, end in zip(times, times[1:], strict=False):
            rain_start, warmth_start = self._weather_at(state, interval, start)
            rain_end, warmth_end = self._weather_at(state, interval, end)
            duration = end - start
            rain_integral += duration * (rain_start + rain_end) / 2
            lower, upper = warmth_start - comfortable, warmth_end - comfortable
            if lower * upper < 0:
                positive = max(lower, upper)
                fraction = positive / abs(upper - lower)
                warmth_integral += duration * fraction * positive / 2
            else:
                warmth_integral += duration * (max(0.0, lower) + max(0.0, upper)) / 2
        duration = ended_at_ms - started_at_ms
        return rain_integral / duration, warmth_integral / duration

    def _advance_needs(
        self,
        event: EventState,
        state: LifeState,
        interval: LifeInterval,
    ) -> dict[str, dict[NeedKind, float]]:
        needs = self.policy.needs
        if needs is None:
            return {}
        values: dict[str, dict[NeedKind, float]] = {
            npc.id: {need: npc.needs[need] for need in needs.enabled} for npc in event.npcs
        }
        rest_profiles = {profile.id: profile for profile in needs.rest_profiles}
        rest_actions = {item.occupancy_claim_id: item for item in state.rest_actions}
        zones = {zone.id: zone for zone in self.policy.weather.zones} if self.policy.weather else {}
        for span in sorted(interval.activity_spans, key=lambda item: item.started_at_ms):
            rates = (
                needs.moving
                if span.kind == "move"
                else (needs.working if span.kind == "watering" else needs.idle)
            )
            changes: dict[NeedKind, float] = {
                "thirst": rates.thirst_per_minute,
                "fatigue": rates.fatigue_per_minute,
                "comfort": rates.comfort_per_minute,
            }
            if span.kind == "rest":
                action = rest_actions[span.occupancy_claim_id or ""]
                profile = rest_profiles[action.profile_id]
                changes["fatigue"] -= profile.fatigue_recovery_per_minute
                changes["comfort"] += profile.comfort_recovery_per_minute
            zone = zones.get(span.exposure_zone_id) if span.exposure_zone_id else None
            exposure = zone.exposure if zone is not None else "outdoor"
            if state.weather is not None and exposure != "indoor":
                rain, warmth = self._weather_averages(
                    state,
                    interval,
                    span.started_at_ms,
                    span.ended_at_ms,
                    needs.comfortable_warmth,
                )
                if exposure == "outdoor":
                    changes["comfort"] -= rain * needs.rain_discomfort_per_minute
                else:
                    warmth *= needs.roofed_warmth_multiplier
                changes["comfort"] -= warmth * needs.warmth_discomfort_per_minute
            minutes = (span.ended_at_ms - span.started_at_ms) / 60000
            for need in needs.enabled:
                values[span.npc_id][need] = max(
                    0.0,
                    min(
                        100.0,
                        values[span.npc_id][need] + changes[need] * minutes,
                    ),
                )
        return values

    def _observe_needs(
        self,
        event: EventState,
        state: LifeState,
        values: dict[str, dict[NeedKind, float]],
    ) -> LifeDelta:
        needs = self.policy.needs
        if needs is None:
            return LifeDelta(state=state)
        previous = {item.npc_id: item for item in state.need_experiences}
        experiences, facts = [], []
        labels: dict[NeedKind, str] = {"thirst": "口渴", "fatigue": "疲劳", "comfort": "舒适"}
        for npc in event.npcs:
            actual = values.get(npc.id, {need: npc.needs[need] for need in needs.enabled})
            bands = {need: int(actual[need] / needs.experience_band_size) for need in needs.enabled}
            old = previous.get(npc.id)
            evidence = list(old.evidence_ids) if old is not None else []
            changed = [
                need
                for need in needs.enabled
                if old is not None and old.bands.get(need) != bands[need]
            ]
            if changed:
                description = "、".join(labels[need] for need in changed)
                fact = self._fact(
                    event,
                    kind="need_experience",
                    text=f"{npc.name}感到自己的{description}程度变化。",
                    source=npc.id,
                    actor_ids=[npc.id],
                    witnesses=[npc.id],
                    public=False,
                    time_ms=event.simulation_time_ms,
                    evidence_ids=evidence,
                    x=npc.x,
                    y=npc.y,
                )
                facts.append(fact)
                evidence = [fact.id]
            experiences.append(
                NeedExperienceState(
                    npc_id=npc.id,
                    bands=bands,
                    evidence_ids=evidence,
                )
            )
        return LifeDelta(
            state=state.model_copy(update={"need_experiences": experiences}),
            facts=facts,
        )

    def _advance_rests(
        self,
        event: EventState,
        state: LifeState,
        interval: LifeInterval,
    ) -> LifeDelta:
        facts: list[FactProposal] = []
        releases: list[SeatRelease] = []
        candidate = state
        for action in state.rest_actions:
            if action.status != "active":
                continue
            elapsed = action.elapsed_ms
            ended, completed = None, False
            for span in sorted(
                (item for item in interval.activity_spans if item.npc_id == action.npc_id),
                key=lambda item: item.started_at_ms,
            ):
                if span.kind != "rest" or span.occupancy_claim_id != action.occupancy_claim_id:
                    ended = span.started_at_ms
                    break
                elapsed = min(action.duration_ms, elapsed + span.ended_at_ms - span.started_at_ms)
                if elapsed == action.duration_ms:
                    ended, completed = span.ended_at_ms, True
                    break
            progressed = action.model_copy(update={"elapsed_ms": elapsed})
            candidate = candidate.model_copy(
                update={
                    "rest_actions": [
                        progressed if item.id == action.id else item
                        for item in candidate.rest_actions
                    ]
                }
            )
            if ended is not None:
                result = self.end_rest(
                    event,
                    candidate,
                    action.npc_id,
                    action.id,
                    voluntary=False,
                    reason="声明的休息时段已完成。" if completed else "实际占位或休息活动已结束。",
                    time_ms=ended,
                    completed=completed,
                )
                candidate = result.state
                facts.extend(result.facts)
                releases.extend(result.seat_releases)
        return LifeDelta(state=candidate, facts=facts, seat_releases=releases)

    def _advance_plants(
        self,
        event: EventState,
        state: LifeState,
        interval: LifeInterval,
        weather_base: LifeState,
    ) -> LifeDelta:
        ecology = self.policy.ecology
        if ecology is None:
            return LifeDelta(state=state)
        if state.season is None:
            raise ValueError("已有植物缺少初始化时冻结的模板季节。")
        definitions = {item.id: item for item in ecology.plants}
        facilities = {item.id: item for item in event.props}
        actions = {item.id: item for item in state.care_actions}
        plants, facts = [], []
        for plant in state.plants:
            if plant.last_advanced_at_ms != interval.started_at_ms:
                raise ValueError("植物推进必须连续，不能重复积分或补算冻结区间。")
            definition = definitions[plant.id]
            facility = facilities[plant.facility_id]
            zone = self.zone_at(facility.x, facility.y)
            exposed = zone is None or zone.exposure == "outdoor"
            care = next(
                (
                    item
                    for item in state.care_actions
                    if item.plant_id == plant.id and item.status == "active"
                ),
                None,
            )
            working = [
                span
                for span in interval.activity_spans
                if care is not None
                and span.kind == "watering"
                and span.occupancy_claim_id == care.occupancy_claim_id
            ]
            cuts = {interval.started_at_ms, interval.ended_at_ms}
            for span in working:
                cuts.update((span.started_at_ms, span.ended_at_ms))
            transition = weather_base.transition
            if transition is not None and transition.status in {"scheduled", "active"}:
                cuts.update(
                    boundary
                    for boundary in (transition.starts_at_ms, transition.ends_at_ms)
                    if interval.started_at_ms < boundary < interval.ended_at_ms
                )
            moisture, applied, rain_received = plant.moisture, 0.0, False
            loss = (
                definition.water_loss_per_minute
                * (definition.seasonal_loss_multipliers[state.season])
            )
            times = sorted(cuts)
            for start, end in zip(times, times[1:], strict=False):
                watering = any(span.started_at_ms <= start < span.ended_at_ms for span in working)
                care_rate = (
                    definition.moisture_gain_per_water_unit * 60000 / definition.care_duration_ms
                    if watering
                    else 0.0
                )
                rain_start, _ = self._weather_at(weather_base, interval, start)
                rain_end, _ = self._weather_at(weather_base, interval, end)
                if not exposed:
                    rain_start = rain_end = 0.0
                rain_received = rain_received or rain_start > 0 or rain_end > 0
                net_start = care_rate - loss + rain_start * definition.rain_gain_per_minute
                net_end = care_rate - loss + rain_end * definition.rain_gain_per_minute
                if net_start * net_end < 0:
                    crossing = start + (end - start) * abs(net_start) / abs(net_end - net_start)
                    moisture = max(
                        0.0,
                        min(
                            100.0,
                            moisture + net_start * (crossing - start) / 120000,
                        ),
                    )
                    moisture = max(
                        0.0,
                        min(
                            100.0,
                            moisture + net_end * (end - crossing) / 120000,
                        ),
                    )
                else:
                    moisture = max(
                        0.0,
                        min(
                            100.0,
                            moisture + (net_start + net_end) * (end - start) / 120000,
                        ),
                    )
                applied += care_rate * (end - start) / 60000
            appearance = plant_appearance(moisture)
            evidence = list(plant.evidence_ids)
            if appearance != plant.appearance:
                causes = list(evidence)
                if applied and care is not None:
                    causes.extend(care.evidence_ids)
                if rain_received and state.weather is not None:
                    causes.extend(state.weather.evidence_ids)
                fact = self._fact(
                    event,
                    kind="plant_condition",
                    text=f"{facility.name}的植物土壤逐渐变为{self._plant_text(appearance)}。",
                    source=facility.id,
                    witnesses=self._nearby(event, facility.x, facility.y),
                    time_ms=interval.ended_at_ms,
                    evidence_ids=causes,
                    x=facility.x,
                    y=facility.y,
                )
                facts.append(fact)
                evidence = [fact.id]
            plants.append(
                plant.model_copy(
                    update={
                        "moisture": moisture,
                        "appearance": appearance,
                        "last_advanced_at_ms": interval.ended_at_ms,
                        "version": plant.version + int(moisture != plant.moisture),
                        "evidence_ids": evidence,
                    }
                )
            )
            if care is not None and applied:
                actions[care.id] = care.model_copy(
                    update={
                        "applied_moisture": min(
                            definition.moisture_gain_per_water_unit,
                            care.applied_moisture + applied,
                        ),
                    }
                )
        return LifeDelta(
            state=state.model_copy(
                update={
                    "plants": plants,
                    "care_actions": list(actions.values()),
                }
            ),
            facts=facts,
        )

    def _advance_cares(
        self,
        event: EventState,
        state: LifeState,
        interval: LifeInterval,
    ) -> LifeDelta:
        candidate = state
        facts: list[FactProposal] = []
        releases: list[SeatRelease] = []
        for action in state.care_actions:
            if action.status != "active":
                continue
            elapsed = action.elapsed_ms
            ended, completed = None, False
            for span in sorted(
                (item for item in interval.activity_spans if item.npc_id == action.npc_id),
                key=lambda item: item.started_at_ms,
            ):
                if span.kind != "watering" or span.occupancy_claim_id != action.occupancy_claim_id:
                    ended = span.started_at_ms
                    break
                elapsed = min(action.duration_ms, elapsed + span.ended_at_ms - span.started_at_ms)
                if elapsed == action.duration_ms:
                    ended, completed = span.ended_at_ms, True
                    break
            progressed = action.model_copy(update={"elapsed_ms": elapsed})
            candidate = candidate.model_copy(
                update={
                    "care_actions": [
                        progressed if item.id == action.id else item
                        for item in candidate.care_actions
                    ]
                }
            )
            if ended is not None:
                result = self.end_care(
                    event,
                    candidate,
                    action.npc_id,
                    action.id,
                    voluntary=False,
                    reason="声明的浇灌时段已完成。" if completed else "实际占位或照料活动已结束。",
                    time_ms=ended,
                    completed=completed,
                )
                candidate = result.state
                facts.extend(result.facts)
                releases.extend(result.seat_releases)
        return LifeDelta(state=candidate, facts=facts, seat_releases=releases)

    def _observe_plants(self, event: EventState, state: LifeState) -> LifeDelta:
        observations = {(item.npc_id, item.plant_id): item for item in state.plant_observations}
        facts = []
        facilities = {item.id: item for item in event.props}
        for plant in state.plants:
            facility = facilities[plant.facility_id]
            for npc_id in self._nearby(event, facility.x, facility.y):
                previous = observations.get((npc_id, plant.id))
                if previous is not None and previous.appearance == plant.appearance:
                    continue
                npc = next(item for item in event.npcs if item.id == npc_id)
                fact = self._fact(
                    event,
                    kind="plant_observation",
                    text=f"{npc.name}实际看见{facility.name}的植物土壤为{self._plant_text(plant.appearance)}。",
                    source=facility.id,
                    actor_ids=[npc_id],
                    witnesses=[npc_id],
                    time_ms=event.simulation_time_ms,
                    evidence_ids=list(plant.evidence_ids),
                    x=npc.x,
                    y=npc.y,
                )
                facts.append(fact)
                observations[(npc_id, plant.id)] = PlantObservation(
                    npc_id=npc_id,
                    plant_id=plant.id,
                    facility_id=plant.facility_id,
                    appearance=plant.appearance,
                    evidence_ids=[fact.id],
                )
        return LifeDelta(
            state=state.model_copy(
                update={
                    "plant_observations": list(observations.values()),
                }
            ),
            facts=facts,
        )

    def advance(self, event: EventState, state: LifeState, interval: LifeInterval) -> LifeDelta:
        self._validate_interval(event, state, interval)
        if interval.started_at_ms == interval.ended_at_ms:
            return LifeDelta(state=state)
        weather_base = state
        needs_updates = self._advance_needs(event, state, interval)
        rests = self._advance_rests(event, state, interval)
        state = rests.state
        weather, transition = state.weather, state.transition
        facts: list[FactProposal] = list(rests.facts)
        if weather is not None and transition is not None:
            if transition.status == "scheduled" and interval.ended_at_ms >= transition.starts_at_ms:
                started = self._fact(
                    event,
                    kind="weather_started",
                    text="本地天气开始缓慢变化。",
                    source=transition.source_id,
                    witnesses=self._witnesses_at(event, interval, transition.starts_at_ms),
                    time_ms=transition.starts_at_ms,
                    evidence_ids=list(transition.evidence_ids),
                )
                facts.append(started)
                weather = weather.model_copy(update={"evidence_ids": [started.id]})
                transition = transition.model_copy(
                    update={
                        "status": "active",
                        "started_at_ms": transition.starts_at_ms,
                        "evidence_ids": [*transition.evidence_ids, started.id],
                    }
                )
            if transition.status == "active":
                active_start = max(interval.started_at_ms, transition.starts_at_ms)
                elapsed = min(
                    transition.duration_ms,
                    transition.elapsed_ms + max(0, interval.ended_at_ms - active_start),
                )
                fraction = elapsed / transition.duration_ms
                cloud = transition.origin_cloud + fraction * (
                    transition.target_cloud - transition.origin_cloud
                )
                rain = transition.origin_rain + fraction * (
                    transition.target_rain - transition.origin_rain
                )
                warmth = transition.origin_warmth + fraction * (
                    transition.target_warmth - transition.origin_warmth
                )
                weather = weather.model_copy(
                    update={
                        "kind": weather_kind(cloud, rain),
                        "cloud": cloud,
                        "rain": rain,
                        "warmth": warmth,
                        "source_id": transition.source_id,
                        "version": weather.version + int(elapsed != transition.elapsed_ms),
                    }
                )
                transition = transition.model_copy(update={"elapsed_ms": elapsed})
                if elapsed == transition.duration_ms:
                    completed = self._fact(
                        event,
                        kind="weather_completed",
                        text="本地天气变化已逐渐趋于稳定。",
                        source=transition.source_id,
                        witnesses=self._witnesses_at(event, interval, transition.ends_at_ms),
                        time_ms=transition.ends_at_ms,
                        evidence_ids=list(transition.evidence_ids),
                    )
                    facts.append(completed)
                    transition = transition.model_copy(
                        update={
                            "status": "completed",
                            "evidence_ids": [*transition.evidence_ids, completed.id],
                        }
                    )
                    weather = weather.model_copy(update={"evidence_ids": [completed.id]})
        state = state.model_copy(
            update={
                "weather": weather,
                "transition": transition,
                "last_advanced_at_ms": interval.ended_at_ms,
            }
        )
        plants = self._advance_plants(event, state, interval, weather_base)
        cares = self._advance_cares(event, plants.state, interval)
        observed = self.observe(event, cares.state)
        body = self._observe_needs(event, observed.state, needs_updates)
        return LifeDelta(
            state=body.state,
            facts=[*facts, *plants.facts, *cares.facts, *observed.facts, *body.facts],
            needs_updates=needs_updates,
            seat_releases=[*rests.seat_releases, *cares.seat_releases],
        )

    def observe(self, event: EventState, state: LifeState) -> LifeDelta:
        self._live(event)
        weather = state.weather
        if weather is None:
            return self._observe_plants(event, state)
        old = {item.npc_id: item for item in state.local_exposures}
        exposures = []
        facts = []
        for npc in event.npcs:
            exposure = self._exposure(npc, weather)
            band = self._band(weather, exposure)
            previous = old.get(npc.id)
            evidence = list(previous.evidence_ids) if previous is not None else []
            if band is not None and (previous is None or previous.observed_weather_band != band):
                text = (
                    "看到当前天空和天气条件发生了变化。"
                    if exposure.sky_visible
                    else "感到细雨落在身上。"
                )
                fact = self._fact(
                    event,
                    kind="weather_observation",
                    text=f"{npc.name}{text}",
                    source=weather.source_id,
                    witnesses=[npc.id],
                    time_ms=event.simulation_time_ms,
                    evidence_ids=list(weather.evidence_ids),
                    actor_ids=[npc.id],
                    public=exposure.sky_visible,
                    x=npc.x,
                    y=npc.y,
                )
                facts.append(fact)
                evidence = [fact.id]
            exposure = exposure.model_copy(
                update={
                    "observed_weather_band": band,
                    "evidence_ids": evidence,
                }
            )
            exposures.append(exposure)
        candidate = state.model_copy(update={"local_exposures": exposures})
        plants = self._observe_plants(event, candidate if candidate != state else state)
        return LifeDelta(state=plants.state, facts=[*facts, *plants.facts])

    def hold(self, event: EventState, state: LifeState, elapsed_ms: int) -> LifeDelta:
        self._live(event)
        if elapsed_ms < 0 or state.last_advanced_at_ms + elapsed_ms != event.simulation_time_ms:
            raise ValueError("冻结生活区间必须匹配权威时钟并更新游标。")
        transition = state.transition
        if transition is not None and transition.status in {"scheduled", "active"}:
            transition = transition.model_copy(
                update={
                    "starts_at_ms": transition.starts_at_ms + elapsed_ms
                    if transition.status == "scheduled"
                    else transition.starts_at_ms,
                    "ends_at_ms": transition.ends_at_ms + elapsed_ms,
                    "held_ms": transition.held_ms + elapsed_ms,
                }
            )
        return LifeDelta(
            state=state.model_copy(
                update={
                    "transition": transition,
                    "last_advanced_at_ms": event.simulation_time_ms,
                    "rest_actions": [
                        item.model_copy(
                            update={
                                "ends_at_ms": item.ends_at_ms + elapsed_ms,
                                "held_ms": item.held_ms + elapsed_ms,
                            }
                        )
                        if item.status == "active"
                        else item
                        for item in state.rest_actions
                    ],
                    "care_actions": [
                        item.model_copy(
                            update={
                                "ends_at_ms": item.ends_at_ms + elapsed_ms,
                                "held_ms": item.held_ms + elapsed_ms,
                            }
                        )
                        if item.status == "active"
                        else item
                        for item in state.care_actions
                    ],
                    "plants": [
                        item.model_copy(
                            update={
                                "last_advanced_at_ms": event.simulation_time_ms,
                            }
                        )
                        for item in state.plants
                    ],
                }
            )
        )

    def reconcile(self, event: EventState, state: LifeState) -> LifeDelta:
        """Close lost physical uses after the authority has settled their preceding spans."""
        self._live(event)
        candidate = state
        facts: list[FactProposal] = []
        releases: list[SeatRelease] = []
        for action in state.rest_actions:
            if action.status == "active" and not self._rest_is_physical(event, action):
                result = self.end_rest(
                    event,
                    candidate,
                    action.npc_id,
                    action.id,
                    voluntary=False,
                    reason="本人已经离开实际休息位置或占位已结束。",
                )
                candidate = result.state
                facts.extend(result.facts)
                releases.extend(result.seat_releases)
        for care in state.care_actions:
            if care.status == "active" and not self._care_is_physical(event, care):
                result = self.end_care(
                    event,
                    candidate,
                    care.npc_id,
                    care.id,
                    voluntary=False,
                    reason="本人已经离开实际照料位置或占位已结束；已取水不返还。",
                )
                candidate = result.state
                facts.extend(result.facts)
                releases.extend(result.seat_releases)
        return LifeDelta(state=candidate, facts=facts, seat_releases=releases)

    def choices(self, event: EventState, state: LifeState, npc_id: str) -> LifeChoiceView:
        npc = next((item for item in event.npcs if item.id == npc_id), None)
        if npc is None:
            raise ValueError("生活观察只能针对本事件已有的人物。")
        exposure = next((item for item in state.local_exposures if item.npc_id == npc_id), None)
        weather = state.weather
        visible = (
            weather is not None
            and exposure is not None
            and (exposure.sky_visible or exposure.rain_exposed)
            and bool(set(exposure.evidence_ids) & set(npc.known_fact_ids))
        )
        observation = None
        if visible and weather is not None and exposure is not None:
            observation = WeatherObservation(
                kind=weather.kind,
                cloud=weather.cloud if exposure.sky_visible else None,
                rain=weather.rain,
                warmth=weather.warmth if exposure.exposure != "indoor" else None,
                source_id=weather.source_id,
                evidence_ids=list(exposure.evidence_ids),
            )
        actions = []
        configuration = self.policy.weather
        if visible and configuration is not None and event.supports("move"):
            facilities = {prop.id: prop for prop in event.props}
            zones = {zone.id: zone for zone in configuration.zones}
            for shelter in configuration.shelters:
                prop, zone = facilities[shelter.facility_id], zones[shelter.zone_id]
                if (
                    not zone.contains(npc.x, npc.y)
                    and hypot(npc.x - prop.x, npc.y - prop.y) <= self.observation_radius
                ):
                    actions.append(
                        LifeActionChoice(
                            code=f"move:{prop.id}",
                            label=f"自主前往{prop.name}的遮蔽处",
                        )
                    )
        rest = next(
            (
                item
                for item in state.rest_actions
                if item.npc_id == npc_id and item.status == "active"
            ),
            None,
        )
        if rest is not None:
            actions.extend(
                [
                    LifeActionChoice(code=f"continue_rest:{rest.id}", label="继续本次实际休息"),
                    LifeActionChoice(code=f"end_rest:{rest.id}", label="自主结束本次实际休息"),
                ]
            )
        elif self.policy.needs is not None and event.supports("rest"):
            available = {
                identity
                for profile in self.policy.needs.rest_profiles
                for identity in profile.facility_ids
            }
            for prop in event.props:
                if (
                    prop.id in available
                    and hypot(npc.x - prop.x, npc.y - prop.y) <= self.interaction_radius
                    and self._seat_offerable(event, npc_id, prop.id)
                ):
                    actions.append(
                        LifeActionChoice(
                            code=f"rest:{prop.id}",
                            label=f"自主申请在{prop.name}实际休息",
                        )
                    )
        needs = self.policy.needs
        if needs is not None and "thirst" in needs.enabled and event.supports("use"):
            beverages: tuple[tuple[DrinkItem, str, str], ...] = (
                ("tea", "drink", "茶"),
                ("water", "drink_water", "水"),
            )
            for prop in event.props:
                if hypot(npc.x - prop.x, npc.y - prop.y) > self.interaction_radius:
                    continue
                for item, prefix, label in beverages:
                    if prop.inventory.get(item, 0) >= 1:
                        actions.append(
                            LifeActionChoice(
                                code=f"{prefix}:{prop.id}",
                                label=f"从{prop.name}实际饮用一份{label}",
                            )
                        )
        plants = [
            item
            for item in state.plant_observations
            if item.npc_id == npc_id
            and set(item.evidence_ids) & set(npc.known_fact_ids)
            and any(
                prop.id == item.facility_id
                and hypot(npc.x - prop.x, npc.y - prop.y) <= self.observation_radius
                for prop in event.props
            )
        ]
        care = next(
            (
                item
                for item in state.care_actions
                if item.npc_id == npc_id and item.status == "active"
            ),
            None,
        )
        if care is not None:
            actions.extend(
                [
                    LifeActionChoice(code=f"continue_care:{care.id}", label="继续本次实际照料"),
                    LifeActionChoice(code=f"stop_care:{care.id}", label="自主停止本次实际照料"),
                ]
            )
        elif rest is None and self.policy.ecology is not None and event.supports("water_plant"):
            busy = {item.plant_id for item in state.care_actions if item.status == "active"}
            for known in plants:
                if known.plant_id in busy:
                    continue
                prop = next(item for item in event.props if item.id == known.facility_id)
                distance = hypot(npc.x - prop.x, npc.y - prop.y)
                if distance > self.interaction_radius:
                    if event.supports("move"):
                        actions.append(
                            LifeActionChoice(
                                code=f"move:{prop.id}",
                                label=f"自主走近{prop.name}的植物",
                            )
                        )
                elif (
                    prop.inventory.get("water", 0) >= 1
                    and prop.inventory.get("watering_can", 0) >= 1
                    and self._seat_offerable(event, npc_id, prop.id)
                ):
                    actions.append(
                        LifeActionChoice(
                            code=f"water_plant:{known.plant_id}",
                            label=f"实际取水照料{prop.name}的植物",
                        )
                    )
        return LifeChoiceView(
            weather=observation,
            rest_action=rest,
            care_action=care,
            plants=plants,
            actions=actions,
        )

    @staticmethod
    def _seat_offerable(event: EventState, npc_id: str, facility_id: str) -> bool:
        if any(
            claim.npc_id == npc_id and claim.status in {"queued", "using"}
            for claim in event.social.seat_claims
        ):
            return False
        prop = next(item for item in event.props if item.id == facility_id)
        rule = next((item for item in event.social.rules if item.resource_id == facility_id), None)
        if rule is None:
            return len(prop.occupants) < prop.capacity or npc_id in prop.occupants
        policy = event.social.policy
        if policy is None:
            return False
        governance = next(
            (item for item in policy.governance if item.resource_id == facility_id), None
        )
        npc = next(item for item in event.npcs if item.id == npc_id)
        return bool(
            governance is not None
            and npc_id in governance.user_ids
            and rule.authorization_fact_id in npc.known_fact_ids
        )

    def public_view(self, state: LifeState) -> LifePublicView:
        configuration = self.policy.weather
        return LifePublicView(
            weather=state.weather,
            transition=state.transition,
            shelters=list(configuration.shelters) if configuration is not None else [],
            rest_actions=list(state.rest_actions),
            season=state.season,
            plants=list(state.plants),
            care_actions=list(state.care_actions),
        )
