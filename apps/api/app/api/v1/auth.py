import logging

from fastapi import APIRouter, status

from app.api.dependencies import AdminClientDep, CurrentUser, UserRepoDep
from app.core.errors import AppError
from app.core.i18n import Msg
from app.schemas.user import User

logger = logging.getLogger(__name__)

router = APIRouter(tags=["auth"])


@router.get("/me", response_model=User)
def read_me(user: CurrentUser) -> User:
    return user


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
async def delete_me(user: CurrentUser, users: UserRepoDep, admin: AdminClientDep) -> None:
    # Sıra önemli: önce uygulama verisi (cascade ile üretimler ve playlist'ler), sonra
    # auth kaydı. Ters sırada auth silinip app verisi kalırsa erişilemeyen yetim veri
    # oluşur; bu sırada ise en kötü durumda kullanıcı temiz bir hesapla geri döner.
    await users.delete_user(user.id)

    if admin is None:
        # Service role key yok (yerel geliştirme): auth kaydı Supabase'de kalır.
        return None

    try:
        await admin.delete_user(user.id)
    except Exception as exc:
        # Loglamak şart: yanıtta gerekçe göstermiyoruz (kullanıcıya faydası yok ve
        # altyapı detayı sızdırır), o yüzden tek teşhis kaynağı bu satır.
        logger.exception("Supabase auth kaydı silinemedi: user_id=%s", user.id)
        raise AppError(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            Msg.ACCOUNT_DELETE_PARTIAL,
        ) from exc

    return None
