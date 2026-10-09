"""Strict life policies and deltas, independent of the authoritative world model."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from choice.values import Coordinate, FactProposal, Identifier, Score, Text, ValueModel

type Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
type WeatherKind = Literal["clear", "cloudy", "light_rain"]
type ExposureKind = Literal["outdoor", "roofed", "indoor"]
type NeedKind = Literal["thirst", "fatigue", "comfort"]
type DrinkItem = Literal["tea", "water"]
type SeasonKind = Literal["春", "夏", "秋", "冬"]
type PlantAppearance = Literal["dry", "balanced", "wet"]
type ActivityKind = Literal["wait", "move", "facility_use", "rest", "watering", "talk"]
type Rate = Annotated[float, Field(ge=0, le=50, allow_inf_nan=False)]
type ComfortRate = Annotated[float, Field(ge=-50, le=50, allow_inf_nan=False)]

_DEFAULT_NEEDS: tuple[NeedKind, ...] = ("thirst", "fatigue", "comfort")


def weather_kind(cloud: float, rain: float) -> WeatherKind:
    if rain > 0:
        return "light_rain"
    return "cloudy" if cloud >= 0.4 else "clear"


def plant_appearance(moisture: float) -> PlantAppearance:
    return "dry" if moisture < 30 else ("balanced" if moisture < 70 else "wet")


class ExposureZone(ValueModel):
    id: Identifier
    min_x: Coordinate
    min_y: Coordinate
    max_x: Coordinate
    max_y: Coordinate
    exposure: ExposureKind
    sky_visible: bool

    @model_validator(mode="after")
    def has_area(self) -> "ExposureZone":
        if self.min_x >= self.max_x or self.min_y >= self.max_y:
            raise ValueError("生活曝光区域必须是有面积的有限矩形。")
        return self

    def contains(self, x: float, y: float) -> bool:
        # Half-open rectangles give shared edges a single spatial authority.
        return self.min_x <= x < self.max_x and self.min_y <= y < self.max_y


class ShelterDefinition(ValueModel):
    facility_id: Identifier
    zone_id: Identifier


class WeatherSourceDefinition(ValueModel):
    id: Identifier
    name: Text
    kind: Literal["local_weather_system"] = "local_weather_system"
    allowed_profile_ids: list[Identifier] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def unique_profiles(self) -> "WeatherSourceDefinition":
        if len(set(self.allowed_profile_ids)) != len(self.allowed_profile_ids):
            raise ValueError("天气来源不能重复声明过渡。")
        return self


class InitialWeather(ValueModel):
    kind: WeatherKind
    cloud: Unit
    rain: Unit
    warmth: Unit
    source_id: Identifier

    @model_validator(mode="after")
    def matches_conditions(self) -> "InitialWeather":
        if self.kind != weather_kind(self.cloud, self.rain):
            raise ValueError("初始普通天气名称必须与云量和雨量相符。")
        return self


class WeatherProfile(ValueModel):
    id: Identifier
    from_kind: WeatherKind
    to_kind: WeatherKind
    precursor_ms: int = Field(ge=1000, le=600000)
    duration_ms: int = Field(ge=1000, le=3600000)
    target_cloud: Unit
    target_rain: Unit
    target_warmth: Unit

    @model_validator(mode="after")
    def ordinary_gradual_transition(self) -> "WeatherProfile":
        adjacent = {
            ("clear", "cloudy"),
            ("cloudy", "clear"),
            ("cloudy", "light_rain"),
            ("light_rain", "cloudy"),
        }
        if (self.from_kind, self.to_kind) not in adjacent:
            raise ValueError("天气只能按晴天、多云和小雨之间的相邻普通状态渐变。")
        if self.to_kind != weather_kind(self.target_cloud, self.target_rain):
            raise ValueError("天气过渡的终点条件必须与普通天气名称相符。")
        return self


class WeatherConfiguration(ValueModel):
    initial: InitialWeather
    zones: list[ExposureZone] = Field(default_factory=list, max_length=100)
    shelters: list[ShelterDefinition] = Field(default_factory=list, max_length=100)
    sources: list[WeatherSourceDefinition] = Field(min_length=1, max_length=16)
    profiles: list[WeatherProfile] = Field(min_length=1, max_length=16)

    @model_validator(mode="after")
    def valid_references(self) -> "WeatherConfiguration":
        identities = (
            [zone.id for zone in self.zones]
            + [source.id for source in self.sources]
            + [profile.id for profile in self.profiles]
        )
        if len(set(identities)) != len(identities):
            raise ValueError("生活区域、天气来源与过渡身份必须唯一。")
        sources = {source.id: source for source in self.sources}
        profiles = {profile.id for profile in self.profiles}
        if self.initial.source_id not in sources:
            raise ValueError("初始天气必须引用模板已有的本地合理来源。")
        for source in self.sources:
            if not set(source.allowed_profile_ids) <= profiles:
                raise ValueError("天气来源引用了未声明的过渡。")
        zones = {zone.id: zone for zone in self.zones}
        facilities = [shelter.facility_id for shelter in self.shelters]
        if len(set(facilities)) != len(facilities):
            raise ValueError("每个遮蔽设施只能引用一个真实区域。")
        for shelter in self.shelters:
            zone = zones.get(shelter.zone_id)
            if zone is None or zone.exposure == "outdoor":
                raise ValueError("遮蔽设施必须引用已有的屋顶或室内区域。")
        for index, zone in enumerate(self.zones):
            for other in self.zones[index + 1 :]:
                separated = (
                    zone.max_x <= other.min_x
                    or other.max_x <= zone.min_x
                    or zone.max_y <= other.min_y
                    or other.max_y <= zone.min_y
                )
                if not separated:
                    raise ValueError("首版生活曝光区域不能重叠。")
        return self


class NeedRates(ValueModel):
    thirst_per_minute: Rate = 0.2
    fatigue_per_minute: Rate = 0.0
    comfort_per_minute: ComfortRate = 0.0


class RestProfile(ValueModel):
    id: Identifier
    facility_ids: list[Identifier] = Field(min_length=1, max_length=100)
    duration_ms: int = Field(ge=1000, le=3600000)
    fatigue_recovery_per_minute: Rate
    comfort_recovery_per_minute: Rate = 0.0

    @model_validator(mode="after")
    def executable_recovery(self) -> "RestProfile":
        if len(set(self.facility_ids)) != len(self.facility_ids):
            raise ValueError("休息配置不能重复引用设施。")
        if self.fatigue_recovery_per_minute == 0 and self.comfort_recovery_per_minute == 0:
            raise ValueError("实际休息必须声明有界的恢复条件。")
        return self


class NeedProfile(ValueModel):
    enabled: list[NeedKind] = Field(
        default_factory=lambda: list(_DEFAULT_NEEDS), min_length=1, max_length=3
    )
    idle: NeedRates = Field(default_factory=NeedRates)
    moving: NeedRates = Field(
        default_factory=lambda: NeedRates(
            thirst_per_minute=1.0,
            fatigue_per_minute=2.0,
            comfort_per_minute=-0.5,
        )
    )
    working: NeedRates = Field(
        default_factory=lambda: NeedRates(
            thirst_per_minute=0.8,
            fatigue_per_minute=1.0,
            comfort_per_minute=-0.3,
        )
    )
    rain_discomfort_per_minute: Rate = 6.0
    warmth_discomfort_per_minute: Rate = 4.0
    comfortable_warmth: Unit = 0.6
    roofed_warmth_multiplier: Unit = 0.25
    drink_tea_relief: Score = 25.0
    drink_water_relief: Score = 30.0
    experience_band_size: float = Field(default=25.0, ge=5, le=50, allow_inf_nan=False)
    rest_profiles: list[RestProfile] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def available_needs(self) -> "NeedProfile":
        if len(set(self.enabled)) != len(self.enabled):
            raise ValueError("生活需要不能重复启用。")
        facilities = [
            identity for profile in self.rest_profiles for identity in profile.facility_ids
        ]
        if len(set(facilities)) != len(facilities):
            raise ValueError("同一设施必须只有一个明确的休息过程，不能暗选配置。")
        if len({profile.id for profile in self.rest_profiles}) != len(self.rest_profiles):
            raise ValueError("休息过程身份必须唯一。")
        if "fatigue" in self.enabled and not any(
            profile.fatigue_recovery_per_minute > 0 for profile in self.rest_profiles
        ):
            raise ValueError("启用疲劳需要必须声明实际可执行的休息恢复过程。")
        return self


def _seasonal_multipliers() -> dict[SeasonKind, float]:
    return {"春": 1.0, "夏": 1.0, "秋": 1.0, "冬": 1.0}


class PlantDefinition(ValueModel):
    id: Identifier
    facility_id: Identifier
    initial_moisture: Score
    water_loss_per_minute: Rate
    rain_gain_per_minute: Rate = 0.0
    moisture_gain_per_water_unit: Score
    care_duration_ms: int = Field(ge=1000, le=3600000)
    seasonal_loss_multipliers: dict[
        SeasonKind, Annotated[float, Field(ge=0, le=5, allow_inf_nan=False)]
    ] = Field(default_factory=_seasonal_multipliers)

    @model_validator(mode="after")
    def all_seasons(self) -> "PlantDefinition":
        if set(self.seasonal_loss_multipliers) != {"春", "夏", "秋", "冬"}:
            raise ValueError("简化植物季节损耗必须明确声明已有四季的有限系数。")
        if self.moisture_gain_per_water_unit == 0:
            raise ValueError("植物照料必须有真实且有界的水分效果。")
        return self


class EcologyConfiguration(ValueModel):
    plants: list[PlantDefinition] = Field(min_length=1, max_length=1)


class LifeConfiguration(ValueModel):
    schema_version: Literal[1] = 1
    weather: WeatherConfiguration | None = None
    needs: NeedProfile | None = None
    ecology: EcologyConfiguration | None = None

    def namespace(self, event_id: str) -> "LifeConfiguration":
        data = self.model_dump(mode="json")
        weather = data["weather"]
        if weather is not None:
            weather["initial"]["source_id"] = f"{event_id}:{weather['initial']['source_id']}"
            for collection in ("zones", "sources", "profiles"):
                for entity in weather[collection]:
                    entity["id"] = f"{event_id}:{entity['id']}"
            for source in weather["sources"]:
                source["allowed_profile_ids"] = [
                    f"{event_id}:{identity}" for identity in source["allowed_profile_ids"]
                ]
            for shelter in weather["shelters"]:
                for field in ("facility_id", "zone_id"):
                    shelter[field] = f"{event_id}:{shelter[field]}"
        needs = data["needs"]
        if needs is not None:
            for profile in needs["rest_profiles"]:
                profile["id"] = f"{event_id}:{profile['id']}"
                profile["facility_ids"] = [
                    f"{event_id}:{identity}" for identity in profile["facility_ids"]
                ]
        ecology = data["ecology"]
        if ecology is not None:
            for plant in ecology["plants"]:
                for field in ("id", "facility_id"):
                    plant[field] = f"{event_id}:{plant[field]}"
        return LifeConfiguration.model_validate(data)


class TransitionWeatherStep(ValueModel):
    kind: Literal["transition_weather"] = "transition_weather"
    source_id: Identifier
    profile_id: Identifier


class WeatherState(ValueModel):
    kind: WeatherKind
    cloud: Unit
    rain: Unit
    warmth: Unit
    source_id: Identifier
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=32)
    version: int = Field(default=0, ge=0)


class WeatherTransitionState(ValueModel):
    id: Identifier
    request_id: Identifier
    source_id: Identifier
    profile_id: Identifier
    from_kind: WeatherKind
    to_kind: WeatherKind
    origin_cloud: Unit
    origin_rain: Unit
    origin_warmth: Unit
    target_cloud: Unit
    target_rain: Unit
    target_warmth: Unit
    scheduled_at_ms: int = Field(ge=0)
    starts_at_ms: int = Field(ge=0)
    started_at_ms: int | None = Field(default=None, ge=0)
    ends_at_ms: int = Field(ge=0)
    duration_ms: int = Field(ge=1000, le=3600000)
    elapsed_ms: int = Field(default=0, ge=0)
    held_ms: int = Field(default=0, ge=0)
    status: Literal["scheduled", "active", "completed", "cancelled"] = "scheduled"
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def valid_time(self) -> "WeatherTransitionState":
        if self.starts_at_ms < self.scheduled_at_ms or self.ends_at_ms < self.starts_at_ms:
            raise ValueError("天气过程的时间边界无效。")
        if self.elapsed_ms > self.duration_ms:
            raise ValueError("天气过程不能超过声明的持续时间。")
        if self.status in {"active", "completed"} and self.started_at_ms is None:
            raise ValueError("生效天气过程必须保存真实开始时间。")
        return self


class LocalExposure(ValueModel):
    npc_id: Identifier
    zone_id: Identifier | None = None
    exposure: ExposureKind
    rain_exposed: bool
    sky_visible: bool
    observed_weather_band: str | None = None
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=32)


class NeedExperienceState(ValueModel):
    npc_id: Identifier
    bands: dict[NeedKind, Annotated[int, Field(ge=0, le=20)]] = Field(default_factory=dict)
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=32)


class RestActionState(ValueModel):
    id: Identifier
    npc_id: Identifier
    facility_id: Identifier
    profile_id: Identifier
    occupancy_claim_id: Identifier
    started_at_ms: int = Field(ge=0)
    ends_at_ms: int = Field(ge=0)
    elapsed_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(ge=1000, le=3600000)
    held_ms: int = Field(default=0, ge=0)
    ended_at_ms: int | None = Field(default=None, ge=0)
    status: Literal["active", "completed", "interrupted"] = "active"
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def actual_rest_time(self) -> "RestActionState":
        if self.ends_at_ms < self.started_at_ms or self.elapsed_ms > self.duration_ms:
            raise ValueError("实际休息的时间和进度必须有界。")
        if (self.status == "active") != (self.ended_at_ms is None):
            raise ValueError("结束的休息必须保留真实结束时刻。")
        return self


class SeatRelease(ValueModel):
    npc_id: Identifier
    facility_id: Identifier
    occupancy_claim_id: Identifier
    reason: Text
    time_ms: int = Field(ge=0)
    voluntary: bool = False


class InventoryConsumption(ValueModel):
    prop_id: Identifier
    item: DrinkItem
    quantity: Literal[1] = 1
    expected_version: int = Field(ge=0)
    expected_quantity: int = Field(ge=1, le=1000)
    fact_id: Identifier


class PlantState(ValueModel):
    id: Identifier
    facility_id: Identifier
    moisture: Score
    appearance: PlantAppearance
    last_advanced_at_ms: int = Field(ge=0)
    version: int = Field(default=0, ge=0)
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=32)


class CareActionState(ValueModel):
    id: Identifier
    npc_id: Identifier
    plant_id: Identifier
    facility_id: Identifier
    occupancy_claim_id: Identifier
    water_units_taken: Literal[1] = 1
    consumption_fact_id: Identifier
    started_at_ms: int = Field(ge=0)
    ends_at_ms: int = Field(ge=0)
    elapsed_ms: int = Field(default=0, ge=0)
    duration_ms: int = Field(ge=1000, le=3600000)
    held_ms: int = Field(default=0, ge=0)
    applied_moisture: Score = 0.0
    ended_at_ms: int | None = Field(default=None, ge=0)
    status: Literal["active", "completed", "interrupted"] = "active"
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def actual_care_time(self) -> "CareActionState":
        if self.ends_at_ms < self.started_at_ms or self.elapsed_ms > self.duration_ms:
            raise ValueError("实际照料的时间和进度必须有界。")
        if (self.status == "active") != (self.ended_at_ms is None):
            raise ValueError("结束的照料必须保留真实结束时刻。")
        return self


class PlantObservation(ValueModel):
    npc_id: Identifier
    plant_id: Identifier
    facility_id: Identifier
    appearance: PlantAppearance
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=32)


class LifeState(ValueModel):
    weather_sources: list[WeatherSourceDefinition] = Field(default_factory=list, max_length=16)
    weather: WeatherState | None = None
    transition: WeatherTransitionState | None = None
    local_exposures: list[LocalExposure] = Field(default_factory=list, max_length=100)
    need_experiences: list[NeedExperienceState] = Field(default_factory=list, max_length=100)
    rest_actions: list[RestActionState] = Field(default_factory=list, max_length=1000)
    season: SeasonKind | None = None
    plants: list[PlantState] = Field(default_factory=list, max_length=1)
    care_actions: list[CareActionState] = Field(default_factory=list, max_length=1000)
    plant_observations: list[PlantObservation] = Field(default_factory=list, max_length=100)
    last_advanced_at_ms: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def unique_state(self) -> "LifeState":
        for identities in (
            [item.npc_id for item in self.local_exposures],
            [item.npc_id for item in self.need_experiences],
            [item.id for item in self.rest_actions],
            [item.npc_id for item in self.rest_actions if item.status == "active"],
            [item.id for item in self.care_actions],
            [item.npc_id for item in self.care_actions if item.status == "active"],
            [item.plant_id for item in self.care_actions if item.status == "active"],
            [item.npc_id for item in self.rest_actions if item.status == "active"]
            + [item.npc_id for item in self.care_actions if item.status == "active"],
        ):
            if len(identities) != len(set(identities)):
                raise ValueError("生活实体和人物活跃过程不能重复。")
        observed = [(item.npc_id, item.plant_id) for item in self.plant_observations]
        if len(observed) != len(set(observed)):
            raise ValueError("每个人物对同一植物只保存最后一次实际观察。")
        return self


class ActivitySpan(ValueModel):
    npc_id: Identifier
    started_at_ms: int = Field(ge=0)
    ended_at_ms: int = Field(ge=0)
    kind: ActivityKind
    facility_id: Identifier | None = None
    occupancy_claim_id: Identifier | None = None
    exposure_zone_id: Identifier | None = None

    @model_validator(mode="after")
    def positive_interval(self) -> "ActivitySpan":
        if self.ended_at_ms <= self.started_at_ms:
            raise ValueError("真实活动分段必须有正持续时间。")
        if self.kind in {"rest", "watering", "facility_use"} and self.facility_id is None:
            raise ValueError("设施活动必须引用真实设施。")
        if self.kind in {"rest", "watering"} and self.occupancy_claim_id is None:
            raise ValueError("实际休息与照料必须引用同一分配器授予的占位。")
        return self


class LifeInterval(ValueModel):
    event_id: Identifier
    epoch: int = Field(ge=1)
    started_at_ms: int = Field(ge=0)
    ended_at_ms: int = Field(ge=0)
    activity_spans: list[ActivitySpan] = Field(default_factory=list, max_length=10000)

    @model_validator(mode="after")
    def consistent_interval(self) -> "LifeInterval":
        if self.ended_at_ms < self.started_at_ms:
            raise ValueError("生活推进的结束时间不能早于开始时间。")
        for span in self.activity_spans:
            if span.started_at_ms < self.started_at_ms or span.ended_at_ms > self.ended_at_ms:
                raise ValueError("真实活动分段必须位于本次权威推进区间内。")
        return self


class LifeDelta(ValueModel):
    state: LifeState
    facts: list[FactProposal] = Field(default_factory=list, max_length=1000)
    needs_updates: dict[Identifier, dict[NeedKind, Score]] = Field(default_factory=dict)
    seat_releases: list[SeatRelease] = Field(default_factory=list, max_length=100)
    inventory_consumptions: list[InventoryConsumption] = Field(default_factory=list, max_length=100)


class WeatherObservation(ValueModel):
    kind: WeatherKind
    cloud: Unit | None = None
    rain: Unit
    warmth: Unit | None = None
    source_id: Identifier
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=32)


class LifeActionChoice(ValueModel):
    code: Text
    label: Text


class LifeChoiceView(ValueModel):
    weather: WeatherObservation | None = None
    rest_action: RestActionState | None = None
    care_action: CareActionState | None = None
    plants: list[PlantObservation] = Field(default_factory=list, max_length=1)
    actions: list[LifeActionChoice] = Field(default_factory=list, max_length=1000)


class LifePublicView(ValueModel):
    weather: WeatherState | None = None
    transition: WeatherTransitionState | None = None
    shelters: list[ShelterDefinition] = Field(default_factory=list, max_length=100)
    rest_actions: list[RestActionState] = Field(default_factory=list, max_length=1000)
    season: SeasonKind | None = None
    plants: list[PlantState] = Field(default_factory=list, max_length=1)
    care_actions: list[CareActionState] = Field(default_factory=list, max_length=1000)
