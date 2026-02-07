from app.repositories.in_memory import InMemoryRepository
from app.services.orchestrator import OrchestratorService

_repo = InMemoryRepository()
_orchestrator = OrchestratorService(_repo)


def get_orchestrator() -> OrchestratorService:
    return _orchestrator
