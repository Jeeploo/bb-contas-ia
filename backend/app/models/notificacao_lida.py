from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class NotificacaoLida(Base):
    __tablename__ = 'notificacoes_lidas'

    id_usuario: Mapped[int] = mapped_column(ForeignKey('usuarios.id_usuario'), primary_key=True)
    id_prefixo: Mapped[int] = mapped_column(ForeignKey('prefixos.id_prefixo'), primary_key=True)
    evento: Mapped[str] = mapped_column(String(120), primary_key=True)
