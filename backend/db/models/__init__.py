"""ORM 模型注册表 —— 导入即注册"""
from backend.db.models.base import Base
from backend.db.models.user import User, Role, Permission, UserRole, LoginSession
from backend.db.models.client import Client, ClientContact
from backend.db.models.job import Job, JobRequirement
from backend.db.models.candidate import Candidate, ResumeFile, CandidateTag, ResumeView
from backend.db.models.application import Application, ApplicationEvent
from backend.db.models.interview import Interview, Offer
from backend.db.models.warranty import Warranty
from backend.db.models.governance import AuditLog, RateLimit, MemoryAtom
from backend.db.models.ai_chat import AiConversation, AiMessage, AiDailyBrief

__all__ = [
    "Base",
    "User", "Role", "Permission", "UserRole", "LoginSession",
    "Client", "ClientContact",
    "Job", "JobRequirement",
    "Candidate", "ResumeFile", "CandidateTag", "ResumeView",
    "Application", "ApplicationEvent",
    "Interview", "Offer",
    "Warranty",
    "AuditLog", "RateLimit", "MemoryAtom",
    "AiConversation", "AiMessage", "AiDailyBrief",
]
