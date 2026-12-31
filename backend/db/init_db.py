"""建表 + 种子数据"""
import asyncio
from backend.db.session import engine
from backend.db.models import Base
from backend.security.password import hash_password


async def init_db():
    """创建所有表"""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    print("[DB] 所有表已创建")


async def seed_admin():
    """种子管理员"""
    from backend.db.session import AsyncSessionLocal
    from backend.db.models import User, Role, Permission, UserRole

    async with AsyncSessionLocal() as session:
        # 检查是否已有管理员
        from sqlalchemy import select
        result = await session.execute(select(User).where(User.username == "admin"))
        if result.scalar_one_or_none():
            print("[DB] 管理员已存在，跳过")
            return

        # 创建权限
        perms_data = [
            ("client:read", "客户查看", "client"), ("client:write", "客户编辑", "client"),
            ("job:read", "岗位查看", "job"), ("job:write", "岗位编辑", "job"),
            ("candidate:read", "候选人查看", "candidate"), ("candidate:write", "候选人编辑", "candidate"),
            ("application:read", "流程查看", "application"), ("application:write", "流程编辑", "application"),
            ("interview:read", "面试查看", "interview"), ("interview:write", "面试编辑", "interview"),
            ("offer:read", "Offer查看", "offer"), ("offer:write", "Offer编辑", "offer"),
            ("warranty:read", "质保查看", "warranty"), ("warranty:write", "质保编辑", "warranty"),
            ("report:read", "报告查看", "report"), ("search:use", "搜索使用", "search"),
            ("memory:read", "记忆查看", "memory"), ("memory:write", "记忆写入", "memory"),
            ("admin:user", "用户管理", "admin"), ("admin:audit", "审计查看", "admin"),
        ]
        perms = []
        for code, name, module in perms_data:
            p = Permission(code=code, name=name, module=module)
            session.add(p)
            perms.append(p)
        await session.flush()

        # 创建角色
        admin_role = Role(name="admin", description="系统管理员", data_scope="all")
        admin_role.permissions = perms
        consultant_role = Role(name="consultant", description="招聘顾问", data_scope="self")
        consultant_role.permissions = [p for p in perms if p.module != "admin"]
        session.add_all([admin_role, consultant_role])
        await session.flush()

        # 创建管理员
        admin = User(
            username="admin",
            password_hash=hash_password("admin123"),
            display_name="系统管理员",
            is_superuser=True,
        )
        session.add(admin)
        await session.flush()
        session.add(UserRole(user_id=admin.id, role_id=admin_role.id))

        # 创建演示顾问
        demo = User(
            username="consultant",
            password_hash=hash_password("demo123"),
            display_name="演示顾问",
        )
        session.add(demo)
        await session.flush()
        session.add(UserRole(user_id=demo.id, role_id=consultant_role.id))

        await session.commit()
        print("[DB] 种子数据已写入 (admin/admin123, consultant/demo123)")


async def run_init():
    await init_db()
    await seed_admin()


if __name__ == "__main__":
    asyncio.run(run_init())
