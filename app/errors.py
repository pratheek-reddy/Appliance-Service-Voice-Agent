from fastapi import HTTPException


def error_payload(error_code: str, message: str) -> dict:
    return {"error_code": error_code, "message": message}


def raise_api_error(status_code: int, error_code: str, message: str) -> None:
    raise HTTPException(status_code=status_code, detail=error_payload(error_code, message))
