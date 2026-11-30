from typing import Annotated

from fastapi import Depends, Query
from app.api.db_dependency import get_db as get_db
from app.api.auth_dependencies import get_current_user
from app.schemas.leitura_documental import ContextoDocumental


def get_contexto_operacional(id_prefixo: Annotated[int | None, Query(gt=0)] = None, user=Depends(get_current_user)):
    return ContextoDocumental(id_usuario=user.id_usuario, id_prefixo=id_prefixo)
