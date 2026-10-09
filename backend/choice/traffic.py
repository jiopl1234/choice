"""Deterministic movement; every actor competes for the same passage capacity."""

import heapq
from math import ceil, hypot

from choice.traffic_types import (
    ActorKind,
    Journey,
    MotionSpan,
    TrafficAdvance,
    TrafficArrival,
    TrafficDefinition,
    TrafficPosition,
    TrafficState,
)


class TrafficSystem:
    """Pure routing and chronological execution, with no world or model access."""

    def __init__(self, definition: TrafficDefinition) -> None:
        self.definition = definition
        self.nodes = {point.id: point for point in definition.waypoints}
        self.edges = {frozenset((edge.a, edge.b)): edge for edge in definition.passages}
        self.neighbors: dict[str, list[tuple[str, float]]] = {
            identity: [] for identity in self.nodes
        }
        for edge in definition.passages:
            a, b = self.nodes[edge.a], self.nodes[edge.b]
            length = hypot(a.x - b.x, a.y - b.y)
            self.neighbors[a.id].append((b.id, length))
            self.neighbors[b.id].append((a.id, length))

    def route(self, origin_node_id: str, destination_node_id: str) -> list[str]:
        if origin_node_id not in self.nodes or destination_node_id not in self.nodes:
            raise ValueError("路径起点或终点不存在。")
        pending: list[tuple[float, tuple[str, ...]]] = [(0.0, (origin_node_id,))]
        visited: set[str] = set()
        while pending:
            length, path = heapq.heappop(pending)
            node = path[-1]
            if node in visited:
                continue
            visited.add(node)
            if node == destination_node_id:
                return list(path)
            for neighbor, distance in self.neighbors[node]:
                if neighbor not in visited:
                    heapq.heappush(pending, (length + distance, (*path, neighbor)))
        raise ValueError("已有通路不能到达目的地。")

    def preflight(self, source_id: str, destination_id: str) -> None:
        try:
            origin = self.definition.bindings[source_id]
            destination = self.definition.bindings[destination_id]
        except KeyError as error:
            raise ValueError("来源或目的设施没有真实通路绑定。") from error
        self.route(origin, destination)

    def _validate_state(self, state: TrafficState) -> None:
        if state.definition != self.definition:
            raise ValueError("运行行程的路网与事件锁定配置不同。")

    def _state(
        self,
        state: TrafficState,
        journeys: list[Journey],
        *,
        at_ms: int | None = None,
        next_sequence: int | None = None,
    ) -> TrafficState:
        return TrafficState.model_validate(
            {
                **state.model_dump(),
                "journeys": journeys,
                "last_advanced_at_ms": state.last_advanced_at_ms if at_ms is None else at_ms,
                "next_sequence": state.next_sequence if next_sequence is None else next_sequence,
            }
        )

    def request(
        self,
        state: TrafficState,
        *,
        actor_id: str,
        actor_kind: ActorKind,
        source_id: str,
        destination_id: str,
        ready_at_ms: int,
        speed: float = 100.0,
    ) -> TrafficState:
        self._validate_state(state)
        self.preflight(source_id, destination_id)
        if ready_at_ms < state.last_advanced_at_ms:
            raise ValueError("不能在已推进的时间中补登记行程。")
        old = next((item for item in state.journeys if item.actor_id == actor_id), None)
        if old is not None:
            if old.actor_kind != actor_kind:
                raise ValueError("行程主体的种类不能改变。")
            if old.status not in {"arrived", "stopped"}:
                if (
                    old.pending_destination_id or old.destination_id
                ) == destination_id and not old.stop_at_next:
                    return state
                if actor_kind != "npc":
                    raise ValueError("已发出的配送或公告不能改写目的地。")
                if old.status == "moving":
                    changed = old.model_copy(
                        update={"pending_destination_id": destination_id, "stop_at_next": False}
                    )
                    return self._state(
                        state,
                        [changed if item.actor_id == actor_id else item for item in state.journeys],
                    )
        origin = old.path[old.segment_index] if old else self.definition.bindings[source_id]
        destination = self.definition.bindings[destination_id]
        journey = Journey(
            actor_id=actor_id,
            actor_kind=actor_kind,
            source_id=source_id,
            destination_id=destination_id,
            path=self.route(origin, destination),
            speed=speed,
            sequence=state.next_sequence,
            requested_at_ms=state.last_advanced_at_ms,
            ready_at_ms=ready_at_ms,
            queued_at_ms=ready_at_ms,
            status="scheduled",
        )
        return self._state(
            state,
            [item for item in state.journeys if item.actor_id != actor_id] + [journey],
            next_sequence=state.next_sequence + 1,
        )

    def stop(self, state: TrafficState, actor_id: str) -> TrafficState:
        """A new voluntary stop completes an occupied segment to a safe waypoint."""
        self._validate_state(state)
        journeys = []
        for journey in state.journeys:
            if journey.actor_id == actor_id and journey.status not in {"arrived", "stopped"}:
                if journey.actor_kind != "npc":
                    raise ValueError("不能删除已经发生的配送或公告行程。")
                if journey.status == "moving":
                    journey = journey.model_copy(
                        update={"stop_at_next": True, "pending_destination_id": None}
                    )
                else:
                    journey = journey.model_copy(
                        update={"status": "stopped", "arrived_at_ms": state.last_advanced_at_ms}
                    )
            journeys.append(journey)
        return self._state(state, journeys)

    def discard_unstarted(self, state: TrafficState, actor_id: str) -> TrafficState:
        """Cancel only an unstarted source process; in-transit history stays real."""
        self._validate_state(state)
        old = next((item for item in state.journeys if item.actor_id == actor_id), None)
        if old is None:
            return state
        if old.status != "scheduled":
            raise ValueError("已经出发的过程不能撤销成从未发生。")
        return self._state(state, [item for item in state.journeys if item.actor_id != actor_id])

    def position(self, journey: Journey) -> TrafficPosition:
        a = self.nodes[journey.path[journey.segment_index]]
        x, y = a.x, a.y
        passage_id = None
        node_id: str | None = a.id
        if journey.status == "moving":
            b = self.nodes[journey.path[journey.segment_index + 1]]
            fraction = journey.edge_elapsed_ms / journey.edge_duration_ms
            x, y = a.x + (b.x - a.x) * fraction, a.y + (b.y - a.y) * fraction
            passage_id = self.edges[frozenset((a.id, b.id))].id
            node_id = None
        return TrafficPosition(
            actor_id=journey.actor_id,
            actor_kind=journey.actor_kind,
            x=x,
            y=y,
            status=journey.status,
            picked_up=journey.status != "scheduled",
            arrived_at_ms=journey.arrived_at_ms,
            node_id=node_id,
            passage_id=passage_id,
        )

    def progress(self, state: TrafficState, actor_id: str) -> TrafficPosition:
        self._validate_state(state)
        journey = next((item for item in state.journeys if item.actor_id == actor_id), None)
        if journey is None:
            raise ValueError("过程尚未登记到共同通路，不能计算独立捷径。")
        return self.position(journey)

    def _finish_segment(self, journey: Journey, at_ms: int) -> Journey:
        index = journey.segment_index + 1
        update: dict[str, object] = {
            "segment_index": index,
            "edge_elapsed_ms": 0,
            "edge_duration_ms": 0,
            "edge_started_at_ms": None,
            "queued_at_ms": at_ms,
            "status": "waiting",
        }
        if journey.stop_at_next:
            update.update(status="stopped", arrived_at_ms=at_ms, stop_at_next=False)
        elif journey.pending_destination_id is not None:
            destination = journey.pending_destination_id
            path = self.route(journey.path[index], self.definition.bindings[destination])
            update.update(
                destination_id=destination, path=path, segment_index=0, pending_destination_id=None
            )
            if len(path) == 1:
                update.update(status="arrived", arrived_at_ms=at_ms)
        elif index == len(journey.path) - 1:
            update.update(status="arrived", arrived_at_ms=at_ms)
        return journey.model_copy(update=update)

    def _admit(self, journeys: dict[str, Journey], at_ms: int) -> None:
        occupied: dict[str, int] = {}
        for journey in journeys.values():
            if journey.status == "moving":
                edge = self.edges[
                    frozenset(journey.path[journey.segment_index : journey.segment_index + 2])
                ]
                occupied[edge.id] = occupied.get(edge.id, 0) + 1
        waiting = sorted(
            (journey for journey in journeys.values() if journey.status == "waiting"),
            key=lambda journey: (journey.queued_at_ms, journey.sequence, journey.actor_id),
        )
        for journey in waiting:
            a, b = (
                self.nodes[n]
                for n in journey.path[journey.segment_index : journey.segment_index + 2]
            )
            edge = self.edges[frozenset((a.id, b.id))]
            if occupied.get(edge.id, 0) >= edge.capacity:
                continue
            occupied[edge.id] = occupied.get(edge.id, 0) + 1
            journeys[journey.actor_id] = journey.model_copy(
                update={
                    "status": "moving",
                    "edge_started_at_ms": at_ms,
                    "edge_elapsed_ms": 0,
                    "edge_duration_ms": max(
                        1, ceil(hypot(a.x - b.x, a.y - b.y) / journey.speed * 1000)
                    ),
                }
            )

    def advance(self, state: TrafficState, to_ms: int) -> TrafficAdvance:
        self._validate_state(state)
        if to_ms < state.last_advanced_at_ms:
            raise ValueError("通路不能倒退或重复消费已经过去的时间。")
        journeys = {journey.actor_id: journey for journey in state.journeys}
        current = state.last_advanced_at_ms
        arrivals: list[TrafficArrival] = []
        spans: list[MotionSpan] = []
        while True:
            for identity, journey in list(journeys.items()):
                previous = journey.status
                if previous == "moving" and journey.edge_elapsed_ms == journey.edge_duration_ms:
                    journey = self._finish_segment(journey, current)
                elif previous == "scheduled" and journey.ready_at_ms <= current:
                    journey = journey.model_copy(
                        update={
                            "status": "arrived" if len(journey.path) == 1 else "waiting",
                            "arrived_at_ms": current if len(journey.path) == 1 else None,
                        }
                    )
                journeys[identity] = journey
                if previous not in {"arrived", "stopped"} and journey.status in {
                    "arrived",
                    "stopped",
                }:
                    arrivals.append(
                        TrafficArrival(
                            actor_id=identity,
                            actor_kind=journey.actor_kind,
                            at_ms=current,
                            node_id=journey.path[journey.segment_index],
                            destination_id=journey.destination_id,
                            status="arrived" if journey.status == "arrived" else "stopped",
                        )
                    )
            self._admit(journeys, current)
            if current == to_ms:
                break
            boundaries = [to_ms]
            for journey in journeys.values():
                if journey.status == "scheduled":
                    boundaries.append(journey.ready_at_ms)
                elif journey.status == "moving":
                    boundaries.append(current + journey.edge_duration_ms - journey.edge_elapsed_ms)
            following = min(boundary for boundary in boundaries if boundary > current)
            elapsed = following - current
            for identity, journey in list(journeys.items()):
                before = self.position(journey)
                updated = journey
                if journey.status == "moving":
                    updated = journey.model_copy(
                        update={"edge_elapsed_ms": journey.edge_elapsed_ms + elapsed}
                    )
                elif journey.status == "waiting":
                    updated = journey.model_copy(update={"wait_ms": journey.wait_ms + elapsed})
                after = self.position(updated)
                spans.append(
                    MotionSpan(
                        actor_id=identity,
                        actor_kind=journey.actor_kind,
                        started_at_ms=current,
                        ended_at_ms=following,
                        start_x=before.x,
                        start_y=before.y,
                        end_x=after.x,
                        end_y=after.y,
                        moving=journey.status == "moving",
                        passage_id=before.passage_id,
                    )
                )
                journeys[identity] = updated
            current = following
        final = self._state(state, list(journeys.values()), at_ms=to_ms)
        return TrafficAdvance(
            state=final,
            positions=[self.position(j) for j in final.journeys],
            arrivals=arrivals,
            spans=spans,
        )

    def hold(self, state: TrafficState, elapsed_ms: int) -> TrafficState:
        """Freeze causal time without rewriting an already-entered passage's history."""
        self._validate_state(state)
        if elapsed_ms < 0:
            raise ValueError("冻结时长不能为负。")
        journeys = [
            journey.model_copy(
                update={
                    "held_ms": journey.held_ms + elapsed_ms,
                    **(
                        {
                            "ready_at_ms": journey.ready_at_ms + elapsed_ms,
                            "queued_at_ms": journey.queued_at_ms + elapsed_ms,
                        }
                        if journey.status == "scheduled"
                        else {}
                    ),
                }
            )
            if journey.status not in {"arrived", "stopped"}
            else journey
            for journey in state.journeys
        ]
        return self._state(state, journeys, at_ms=state.last_advanced_at_ms + elapsed_ms)
