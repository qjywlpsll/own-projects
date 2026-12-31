"""全局异常处理"""
from fastapi import Request
from fastapi.responses import JSONResponse


class OrionError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        self.code = code
        self.message = message
        self.status = status


class NotFoundError(OrionError):
    def __init__(self, resource: str, id: int | str):
        super().__init__("NOT_FOUND", f"{resource} #{id} 不存在", 404)


class DuplicateError(OrionError):
    def __init__(self, resource: str, field: str, value: str):
        super().__init__("DUPLICATE", f"{resource} 的 {field}={value} 已存在", 409)


class StateError(OrionError):
    def __init__(self, message: str):
        super().__init__("INVALID_STATE", message, 422)


async def orion_error_handler(request: Request, exc: OrionError):
    return JSONResponse(status_code=exc.status, content={"error": exc.code, "message": exc.message})
