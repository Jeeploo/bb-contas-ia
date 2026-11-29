"""Popula um PostgreSQL dedicado à demonstração autenticada, sob comando explícito."""
import argparse
from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sys

from PIL import Image, ImageDraw
from sqlalchemy import select, text
from sqlalchemy.engine import make_url

TARGET_EXPLICITO = os.environ.get('DATABASE_URL')
REMOTO_EXPLICITO = os.environ.get('BB_SEED_REMOTO_DEDICADO') == 'true'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings
from app.core.database import SessionLocal
from app.models import (
    Alcada, Concessionaria, Documento, Localidade, PerfilProcessamento, Prefixo,
    RegraCalculo, UnidadeConsumidora, Usuario, UsuarioPrefixo,
)
from app.models.auth_demo import CredencialDemo
from app.processing.storage import get_document_storage
from app.schemas.leitura_documental import ContextoDocumental, LeituraDocumental
from app.services.auth_demo import hash_secret, verify_secret
from app.services.interpretacao_documental import InterpretacaoDocumentalService
from app.services.jornada_demo import JornadaDemoService

INICIO = date(2026, 1, 1)
ORIGEM = 'seed_publicacao_demo_v1'
PERFIS = {
    'DEMO-maker': ('Maker Recife DEMO', 'maker', ('REC',)),
    'DEMO-maker-paulista': ('Maker Paulista DEMO', 'maker', ('PAU',)),
    'DEMO-maker-multi': ('Maker Multi-Prefixo DEMO', 'maker', ('REC', 'PAU')),
    'DEMO-checker': ('Checker DEMO', 'checker', ('REC', 'PAU')),
    'DEMO-limite-baixo': ('Checker Alçada Reduzida DEMO', 'limite-baixo', ('REC',)),
}


def garantir(session, model, chave, **campos):
    registro = session.scalars(select(model).filter_by(**chave)).one_or_none()
    if registro is None:
        registro = model(**chave, **campos)
        session.add(registro)
        session.flush()
    elif any(getattr(registro, k) != v for k, v in campos.items()):
        raise RuntimeError(f'Cadastro existente incompatível em {model.__name__}. Dados preservados.')
    return registro


def provisionar(session, acessos):
    prefixos, usuarios, concessionarias = {}, {}, {}
    for sigla, municipio in [('REC', 'Recife'), ('PAU', 'Paulista')]:
        local = garantir(session, Localidade, {'codigo_localidade': f'PUB-DEMO-{sigla}'},
                         estado='PE', municipio=municipio, regiao='Nordeste')
        diretoria = garantir(session, Prefixo, {'codigo_prefixo': f'PUB-DEMO-DIR-{sigla}'},
                             nome=f'Diretoria fictícia {sigla}', tipo_prefixo='diretoria',
                             situacao='ativo', id_localidade=local.id_localidade)
        super_ = garantir(session, Prefixo, {'codigo_prefixo': f'PUB-DEMO-SUP-{sigla}'},
                          nome=f'Superintendência fictícia {sigla}', tipo_prefixo='superintendencia',
                          situacao='ativo', id_localidade=local.id_localidade, id_diretoria=diretoria.id_prefixo)
        prefixos[sigla] = garantir(session, Prefixo, {'codigo_prefixo': f'{sigla}-DEMO'},
                                    nome=f'Unidade fictícia {municipio}', tipo_prefixo='agencia',
                                    situacao='ativo', id_localidade=local.id_localidade,
                                    id_superintendencia=super_.id_prefixo, id_diretoria=diretoria.id_prefixo)
    for tipo, cnpj in [('agua', '00000000000980'), ('energia', '00000000000981')]:
        concessionaria = garantir(session, Concessionaria, {'cnpj': cnpj},
                                  razao_social=f'FORNECEDORA FICTICIA {tipo.upper()} DEMO',
                                  tipo_servico=tipo, ativo=True)
        concessionarias[tipo] = concessionaria
        regra = garantir(session, RegraCalculo, {'nome_regra': f'Publicação DEMO {tipo}', 'versao': '1'},
                         categoria=tipo, situacao='ativa', data_inicio_vigencia=INICIO)
        for sigla, prefixo in prefixos.items():
            for sufixo in ('', '-02'):
                garantir(session, UnidadeConsumidora,
                         {'id_concessionaria': concessionaria.id_concessionaria,
                          'unidade_consumidora': unidade(sigla, tipo) + sufixo},
                         id_prefixo=prefixo.id_prefixo, ativo=True, endereco_referencia='Endereço fictício DEMO')
            garantir(session, PerfilProcessamento, {'id_prefixo': prefixo.id_prefixo, 'tipo_servico': tipo},
                     id_regra=regra.id_regra, id_concessionaria=concessionaria.id_concessionaria,
                     estrategia='VALOR_INTEGRAL' if tipo == 'agua' else 'COEFICIENTE',
                     parametros={} if tipo == 'agua' else {'coeficiente': '1.10'},
                     situacao='ativo', data_inicio_vigencia=INICIO)
    for matricula, (nome, funcao, siglas) in PERFIS.items():
        alcada = None
        if funcao in {'checker', 'limite-baixo'}:
            alcada = garantir(session, Alcada, {'nome_nivel': f'Publicação DEMO {funcao}'},
                              limite_financeiro=Decimal('10000' if funcao == 'checker' else '10'),
                              data_inicio_vigencia=INICIO)
        user = garantir(session, Usuario, {'matricula': matricula}, nome=nome, funcao=funcao, situacao='ativo',
                        id_prefixo=prefixos[siglas[0]].id_prefixo, id_alcada=alcada.id_alcada if alcada else None)
        usuarios[matricula] = user
        for i, sigla in enumerate(siglas):
            garantir(session, UsuarioPrefixo, {'id_usuario': user.id_usuario,
                     'id_prefixo': prefixos[sigla].id_prefixo}, ativo=True, principal=i == 0)
        atuais = session.scalars(select(UsuarioPrefixo).where(
            UsuarioPrefixo.id_usuario == user.id_usuario, UsuarioPrefixo.ativo.is_(True))).all()
        if {v.id_prefixo for v in atuais} != {prefixos[s].id_prefixo for s in siglas}:
            raise RuntimeError('Usuário DEMO existente com vínculos externos ao seed.')
        valores = acessos[matricula]
        cred = session.get(CredencialDemo, user.id_usuario)
        if cred is None:
            session.add(CredencialDemo(id_usuario=user.id_usuario, senha_hash=hash_secret(valores['senha']),
                                       fator_hash=hash_secret(valores['segundo_fator'])))
        elif not (verify_secret(valores['senha'], cred.senha_hash)
                  and verify_secret(valores['segundo_fator'], cred.fator_hash)):
            raise RuntimeError('As credenciais existentes não correspondem ao arquivo informado.')
    return prefixos, usuarios, concessionarias


def unidade(sigla, tipo):
    return f'UC-PUB-DEMO-{sigla}-{tipo.upper()}'


def imagem(leitura):
    img = Image.new('RGB', (800, 470), '#ffffff')
    draw = ImageDraw.Draw(img)
    draw.text((40, 35), 'FATURA FICTICIA DEMO / SEM VALIDADE PARA PAGAMENTO', fill='#20285c', font_size=22)
    linhas = [leitura.concessionaria, f'Documento: {leitura.numero_documento}',
              f'Unidade: {leitura.unidade_consumidora}', f'Competencia: {leitura.competencia}',
              f'Municipio: {leitura.municipio} / {leitura.uf}', f'Vencimento: {leitura.data_vencimento}',
              f'Valor original: R$ {leitura.valor_total}', f'Consumo: {leitura.consumo} {leitura.unidade_consumo}']
    draw.multiline_text((40, 100), '\n'.join(linhas), fill='#242424', spacing=10, font_size=20)
    buf = BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return buf


def popular(session, acessos, storage, arquivos):
    # Serializa instâncias deste seed. A transação cobre cadastro, interpretação e decisões.
    session.execute(text('SELECT pg_advisory_xact_lock(83329501)'))
    prefixos, usuarios, fornecedoras = provisionar(session, acessos)
    jornada = JornadaDemoService(session)
    leitura_service = InterpretacaoDocumentalService(session)
    existentes = set(session.scalars(select(Documento.origem).where(Documento.origem.like(f'{ORIGEM}:%'))))
    total = 0
    for sigla, prefixo in prefixos.items():
        maker = usuarios['DEMO-maker' if sigla == 'REC' else 'DEMO-maker-paulista']
        mk = ContextoDocumental(id_usuario=maker.id_usuario, id_prefixo=prefixo.id_prefixo)
        ck = ContextoDocumental(id_usuario=usuarios['DEMO-checker'].id_usuario, id_prefixo=prefixo.id_prefixo)
        for mes in range(5, 11):
            casos = [(tipo, '') for tipo in fornecedoras]
            if mes == 10:
                casos.extend((tipo, ':aprovada') for tipo in fornecedoras)
            for tipo, extra in casos:
                concessionaria = fornecedoras[tipo]
                origem = f'{ORIGEM}:{sigla}:{mes}:{tipo}{extra}'
                if origem in existentes:
                    continue
                energia = tipo == 'energia'
                leitura = LeituraDocumental(
                    tipo_documento='ENERGIA' if energia else 'AGUA', concessionaria=concessionaria.razao_social,
                    numero_documento=f'FICTICIA-{sigla}-{mes:02}-{tipo.upper()}' + ('-02' if extra else ''),
                    unidade_consumidora=unidade(sigla, tipo) + ('-02' if extra else ''), competencia=f'2026-{mes:02}',
                    municipio=prefixo.localidade.municipio, uf='PE', endereco_unidade='Endereço fictício DEMO',
                    data_emissao=date(2026, mes, 5), data_vencimento=date(2026, mes + 1, 20),
                    valor_total=Decimal((440 if energia else 170) + mes * 19 + (48 if sigla == 'PAU' else 0)),
                    consumo=Decimal((350 if energia else 13) + mes * (11 if energia else 2)),
                    unidade_consumo='kWh' if energia else 'm3',
                )
                key = storage.save(imagem(leitura), 'fatura-ficticia.png', 'image/png')
                arquivos.append(key)
                doc = Documento(tipo_documento=leitura.tipo_documento, formato='png', origem=origem,
                                data_recebimento=datetime.now(timezone.utc).replace(tzinfo=None),
                                caminho_arquivo=key, storage_key=key, storage_provider=storage.provider,
                                id_prefixo_contexto=mk.id_prefixo, id_usuario_contexto=mk.id_usuario)
                session.add(doc)
                session.flush()
                id_ = doc.id_documento
                leitura_service.registrar(id_, leitura, mk, commit=False)
                jornada.confirmar(id_, mk, {}, True, commit=False)
                jornada.calcular(id_, mk, commit=False)
                # Outubro tem uma pendência e uma devolução em cada prefixo.
                if mes == 10 and energia and not extra:
                    jornada.decidir(id_, ck, 'rejeitado', '', 'Conferir consumo da fatura fictícia', commit=False)
                elif mes != 10 or extra:
                    if mes == 9 and energia:
                        jornada.decidir(id_, ck, 'rejeitado', '', 'Conferir dados do documento fictício', commit=False)
                        jornada.confirmar(id_, mk, {}, True, commit=False)
                        jornada.calcular(id_, mk, commit=False)
                    jornada.decidir(id_, ck, 'aprovado', 'Somente demonstração', commit=False)
                total += 1
    return total


def credenciais(path):
    if path.exists():
        if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
            raise RuntimeError('O arquivo de acesso deve ser privado (modo 0600) e regular.')
        return json.loads(path.read_text())
    acessos = {m: dict(senha=secrets.token_urlsafe(24), segundo_fator=f'{secrets.randbelow(10**8):08}')
               for m in PERFIS}
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), 'w') as target:
        json.dump(acessos, target, indent=2)
    return acessos


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ambiente-demo', action='store_true', required=True)
    parser.add_argument('--arquivo-acessos', type=Path, required=True)
    parser.add_argument('--confirmar-remoto', metavar='HOST/BANCO')
    args = parser.parse_args()
    url = make_url(settings.database_url)
    if (not TARGET_EXPLICITO or not settings.demo_mode or url.get_backend_name() != 'postgresql'
            or not url.database or not url.database.endswith('_demo')):
        parser.error('Informe DATABASE_URL de um PostgreSQL dedicado com sufixo _demo e DEMO_MODE=true.')
    # Impede que parâmetros do driver redirecionem a conexão para outro host.
    if (set(url.query) - {'sslmode', 'sslrootcert'} or not url.host
            or any(os.environ.get(k) for k in ('PGHOSTADDR', 'PGSERVICE', 'PGSERVICEFILE'))):
        parser.error('Use um host explícito na URL e somente parâmetros TLS.')
    if url.host not in {'localhost', '127.0.0.1', '::1'}:
        if ('neon' in url.host.casefold() or url.query.get('sslmode') != 'verify-full'
                or args.confirmar_remoto != f'{url.host}/{url.database}'
                or not REMOTO_EXPLICITO):
            parser.error('Banco remoto exige TLS verificado, confirmação host/banco e autorização dedicada. Neon está bloqueado.')
    acessos = credenciais(args.arquivo_acessos)
    storage = get_document_storage()
    arquivos = []
    try:
        with SessionLocal.begin() as session:
            total = popular(session, acessos, storage, arquivos)
    except Exception:
        for key in arquivos:
            storage.delete(key)
        raise
    print(f'{total} faturas fictícias criadas. Acessos no arquivo privado informado.')


if __name__ == '__main__':
    main()
