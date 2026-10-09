"""Immutable finite-path configuration and shared passage occupancy."""

from collections.abc import Mapping
from math import hypot
from typing import Annotated, Literal

from pydantic import Field, model_validator

from choice.values import Coordinate, Identifier, ValueModel

type ActorKind = Literal["npc", "delivery", "notice"]
type JourneyStatus = Literal["scheduled", "waiting", "moving", "arrived", "stopped"]
type Speed = Annotated[float, Field(ge=1, le=1000, allow_inf_nan=False)]


class Waypoint(ValueModel):
    id: Identifier
    x: Coordinate
    y: Coordinate


class Passage(ValueModel):
    id: Identifier
    a: Identifier
    b: Identifier
    capacity: int = Field(ge=1, le=20)


class TrafficDefinition(ValueModel):
    waypoints: list[Waypoint] = Field(min_length=2, max_length=64)
    passages: list[Passage] = Field(min_length=1, max_length=128)
    bindings: dict[Identifier, Identifier] = Field(min_length=1, max_length=256)

    @model_validator(mode="after")
    def connected_graph(self) -> "TrafficDefinition":
        nodes = {point.id: point for point in self.waypoints}
        if len(nodes) != len(self.waypoints):
            raise ValueError("路点身份不能重复。")
        if len({edge.id for edge in self.passages}) != len(self.passages):
            raise ValueError("通道身份不能重复。")
        if set(nodes) & {edge.id for edge in self.passages}:
            raise ValueError("通道与路点必须使用不同身份。")
        pairs: set[frozenset[str]] = set()
        neighbors: dict[str, set[str]] = {identity: set() for identity in nodes}
        for edge in self.passages:
            if edge.a not in nodes or edge.b not in nodes or edge.a == edge.b:
                raise ValueError("通道必须连接两个真实、不同的路点。")
            a, b = nodes[edge.a], nodes[edge.b]
            if hypot(a.x - b.x, a.y - b.y) == 0:
                raise ValueError("通道不能是零长度。")
            pair = frozenset((edge.a, edge.b))
            if pair in pairs:
                raise ValueError("双向通道不能反向重复声明。")
            pairs.add(pair)
            neighbors[edge.a].add(edge.b)
            neighbors[edge.b].add(edge.a)
        if not set(self.bindings.values()) <= set(nodes):
            raise ValueError("实体绑定的路点不存在。")
        visited: set[str] = set()
        pending = [self.waypoints[0].id]
        while pending:
            identity = pending.pop()
            if identity in visited:
                continue
            visited.add(identity)
            pending.extend(neighbors[identity] - visited)
        if visited != set(nodes):
            raise ValueError("启用的通路必须连通，不能留下不可达的地点。")
        return self

    def validate_entities(
        self, entities: Mapping[str, tuple[float, float]], width: float, height: float
    ) -> None:
        """Validate authoring references before any event or reservation exists."""
        if set(self.bindings) != set(entities):
            raise ValueError("通路须完整绑定本事件人物、设施与供给点，不能引用其他实体。")
        nodes = {point.id: point for point in self.waypoints}
        if set(nodes) & set(entities) or {edge.id for edge in self.passages} & set(entities):
            raise ValueError("路网实体不能与人物、设施或供给点重名。")
        if any(point.x > width or point.y > height for point in self.waypoints):
            raise ValueError("路点超出事件区域。")
        for identity, (x, y) in entities.items():
            node = nodes[self.bindings[identity]]
            if (node.x, node.y) != (x, y):
                raise ValueError("通路绑定位置必须与真实实体初始位置一致。")

    def namespaced(self, event_id: str) -> "TrafficDefinition":
        def scoped(identity: str) -> str:
            return f"{event_id}:{identity}"

        return TrafficDefinition(
            waypoints=[Waypoint(id=scoped(p.id), x=p.x, y=p.y) for p in self.waypoints],
            passages=[
                Passage(id=scoped(e.id), a=scoped(e.a), b=scoped(e.b), capacity=e.capacity)
                for e in self.passages
            ],
            bindings={scoped(entity): scoped(node) for entity, node in self.bindings.items()},
        )


class Journey(ValueModel):
    actor_id: Identifier
    actor_kind: ActorKind
    source_id: Identifier
    destination_id: Identifier
    path: list[Identifier] = Field(min_length=1, max_length=64)
    speed: Speed
    sequence: int = Field(ge=0)
    requested_at_ms: int = Field(ge=0)
    ready_at_ms: int = Field(ge=0)
    queued_at_ms: int = Field(ge=0)
    status: JourneyStatus
    segment_index: int = Field(default=0, ge=0)
    edge_started_at_ms: int | None = Field(default=None, ge=0)
    edge_elapsed_ms: int = Field(default=0, ge=0)
    edge_duration_ms: int = Field(default=0, ge=0)
    wait_ms: int = Field(default=0, ge=0)
    held_ms: int = Field(default=0, ge=0)
    arrived_at_ms: int | None = Field(default=None, ge=0)
    pending_destination_id: Identifier | None = None
    stop_at_next: bool = False

    @model_validator(mode="after")
    def coherent_progress(self) -> "Journey":
        if self.segment_index >= len(self.path):
            raise ValueError("行程进度超出真实路径。")
        if self.status == "moving":
            if (
                self.segment_index + 1 >= len(self.path)
                or self.edge_started_at_ms is None
                or self.edge_duration_ms < 1
                or self.edge_elapsed_ms >= self.edge_duration_ms
            ):
                raise ValueError("移动行程须有未完成的真实路段。")
        elif self.edge_elapsed_ms != 0 or self.edge_duration_ms != 0:
            raise ValueError("不在通道中的行程不能保留路段进度。")
        if self.status == "waiting" and self.segment_index + 1 >= len(self.path):
            raise ValueError("通路等候须有下一段真实路径。")
        if self.ready_at_ms < self.requested_at_ms:
            raise ValueError("不能在请求发生前开始行程。")
        if (self.arrived_at_ms is not None) != (self.status in {"arrived", "stopped"}):
            raise ValueError("只有实际结束的行程可以记录结束时间。")
        if self.status == "arrived" and self.segment_index != len(self.path) - 1:
            raise ValueError("行程必须走完路径才能到达。")
        return self


class TrafficState(ValueModel):
    definition: TrafficDefinition
    journeys: list[Journey] = Field(default_factory=list, max_length=2048)
    last_advanced_at_ms: int = Field(default=0, ge=0)
    next_sequence: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def coherent_occupancy(self) -> "TrafficState":
        if len({journey.actor_id for journey in self.journeys}) != len(self.journeys):
            raise ValueError("同一实体不能拥有两个当前行程。")
        edges = {frozenset((edge.a, edge.b)): edge for edge in self.definition.passages}
        nodes = {point.id for point in self.definition.waypoints}
        occupied: dict[str, int] = {}
        for journey in self.journeys:
            if not set(journey.path) <= nodes or any(
                frozenset(pair) not in edges
                for pair in zip(journey.path, journey.path[1:], strict=False)
            ):
                raise ValueError("行程只能经过已有相邻路点。")
            if journey.source_id not in self.definition.bindings:
                raise ValueError("行程必须有真实起点实体。")
            destinations = [journey.destination_id]
            if journey.pending_destination_id is not None:
                destinations.append(journey.pending_destination_id)
            if any(identity not in self.definition.bindings for identity in destinations):
                raise ValueError("行程目的地不存在。")
            if journey.sequence >= self.next_sequence:
                raise ValueError("行程序号不能超出已登记的队列。")
            if journey.requested_at_ms > self.last_advanced_at_ms:
                raise ValueError("请求时间不能晚于当前世界时间。")
            if journey.status != "scheduled" and journey.ready_at_ms > self.last_advanced_at_ms:
                raise ValueError("不能提前执行尚未出发的行程。")
            if (
                journey.arrived_at_ms is not None
                and journey.arrived_at_ms > self.last_advanced_at_ms
            ):
                raise ValueError("不能提前记录未来到达。")
            if (
                journey.status == "arrived"
                and journey.path[-1] != self.definition.bindings[journey.destination_id]
            ):
                raise ValueError("行程终点必须是真实目的地的路点。")
            if journey.status == "moving":
                edge = edges[
                    frozenset(journey.path[journey.segment_index : journey.segment_index + 2])
                ]
                occupied[edge.id] = occupied.get(edge.id, 0) + 1
                if occupied[edge.id] > edge.capacity:
                    raise ValueError("相反方向的行程也必须共用通道容量。")
        return self


class TrafficPosition(ValueModel):
    actor_id: Identifier
    actor_kind: ActorKind
    x: Coordinate
    y: Coordinate
    status: JourneyStatus
    picked_up: bool
    arrived_at_ms: int | None = Field(default=None, ge=0)
    node_id: Identifier | None = None
    passage_id: Identifier | None = None


class TrafficArrival(ValueModel):
    actor_id: Identifier
    actor_kind: ActorKind
    at_ms: int = Field(ge=0)
    node_id: Identifier
    destination_id: Identifier
    status: Literal["arrived", "stopped"]


class MotionSpan(ValueModel):
    actor_id: Identifier
    actor_kind: ActorKind
    started_at_ms: int = Field(ge=0)
    ended_at_ms: int = Field(ge=0)
    start_x: Coordinate
    start_y: Coordinate
    end_x: Coordinate
    end_y: Coordinate
    moving: bool
    passage_id: Identifier | None = None


class TrafficAdvance(ValueModel):
    state: TrafficState
    positions: list[TrafficPosition]
    arrivals: list[TrafficArrival]
    spans: list[MotionSpan]
