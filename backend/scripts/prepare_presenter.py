"""Provisiona somente o Demonstrador na base dedicada e grava seus acessos em arquivo privado."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys

from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.core.database import SessionLocal
from app.models import Prefixo, Usuario, UsuarioPrefixo
from app.models.auth_demo import CredencialDemo
from app.services.auth_demo import PRESENTER, hash_secret, presentation_environment


def provisionar(session, senha, fator):
    if not presentation_environment(session):
        raise RuntimeError('Provisionamento exige o ambiente de apresentação e a base dedicada.')
    if session.scalar(select(Usuario.id_usuario).where(Usuario.matricula == PRESENTER)):
        raise RuntimeError('Demonstrador já provisionado. Use o arquivo privado existente.')
    prefixos = list(session.scalars(select(Prefixo).where(Prefixo.situacao == 'ativo').order_by(Prefixo.id_prefixo)))
    if len(prefixos) != 50 or len({p.localidade.estado for p in prefixos}) != 10:
        raise RuntimeError('Esperados 50 prefixos ativos em 10 UFs na base demonstrativa.')
    user = Usuario(matricula=PRESENTER, nome='Demonstrador BB Contas IA', cargo='Demonstrador',
                   funcao='demonstrador', situacao='ativo', id_prefixo=prefixos[0].id_prefixo)
    session.add(user)
    session.flush()
    session.add_all(UsuarioPrefixo(id_usuario=user.id_usuario, id_prefixo=p.id_prefixo,
                                  ativo=True, principal=i == 0) for i, p in enumerate(prefixos))
    session.add(CredencialDemo(id_usuario=user.id_usuario, senha_hash=hash_secret(senha), fator_hash=hash_secret(fator)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arquivo', type=Path, required=True)
    args = parser.parse_args()
    if args.arquivo.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        parser.error('O arquivo privado deve ficar fora do repositório.')
    senha, fator = secrets.token_urlsafe(24), f'{secrets.randbelow(10**8):08}'
    created = False
    try:
        with SessionLocal() as session, session.begin():
            provisionar(session, senha, fator)
            fd = os.open(args.arquivo, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            created = True
            with os.fdopen(fd, 'w', encoding='utf-8') as target:
                json.dump(dict(matricula=PRESENTER, senha=senha, segundo_fator=fator), target)
                target.flush()
                os.fsync(target.fileno())
    except BaseException:
        if created:
            args.arquivo.unlink(missing_ok=True)
        raise
    print('Demonstrador cadastrado. Utilize o arquivo privado informado.')


if __name__ == '__main__':
    main()
