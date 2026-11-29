from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.conta_consumo import ContaConsumo
    from app.models.localidade import Localidade
    from app.models.usuario import Usuario


class Prefixo(Base):
    __tablename__ = "prefixos"

    id_prefixo: Mapped[int] = mapped_column(primary_key=True)
    codigo_prefixo: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(String, nullable=False)
    tipo_prefixo: Mapped[str] = mapped_column(String, nullable=False)
    situacao: Mapped[str] = mapped_column(String, nullable=False)
    id_localidade: Mapped[int] = mapped_column(
        ForeignKey("localidades.id_localidade"), nullable=False
    )

    id_superintendencia: Mapped[int | None] = mapped_column(ForeignKey("prefixos.id_prefixo"))
    id_diretoria: Mapped[int | None] = mapped_column(ForeignKey("prefixos.id_prefixo"))
    superintendencia: Mapped[Prefixo | None] = relationship(foreign_keys=[id_superintendencia], remote_side=[id_prefixo])
    diretoria: Mapped[Prefixo | None] = relationship(foreign_keys=[id_diretoria], remote_side=[id_prefixo])

    localidade: Mapped[Localidade] = relationship(back_populates="prefixos")
    contas: Mapped[list[ContaConsumo]] = relationship(back_populates="prefixo")
    usuarios: Mapped[list[Usuario]] = relationship(back_populates="prefixo")
