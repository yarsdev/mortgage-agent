from fastapi import APIRouter

router = APIRouter(tags=['healthcheck'])

@router.get('/healthcheck')
def healthcheck() -> dict[str, str]:
    return { 'status': 'ok' }
