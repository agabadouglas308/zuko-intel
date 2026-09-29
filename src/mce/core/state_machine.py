from enum import Enum

class MissionState(Enum):
    IDLE = "idle"
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    EXECUTING = "executing"
    PAUSED = "paused"
    COMPLETED = "completed"
    ABORTED = "aborted"
    FAILED = "failed"

class StateMachine:
    def __init__(self):
        self.state = MissionState.IDLE
    def transition_to(self, new_state):
        print(f"[STATE] Transitioning: {self.state.value} -> {new_state.value}")
        self.state = new_state
        return True
    def is_executable(self):
        return self.state in [MissionState.APPROVED, MissionState.EXECUTING]
