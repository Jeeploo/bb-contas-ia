"""Popula um PostgreSQL dedicado à demonstração autenticada, sob comando explícito."""
import argparse
from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
from urllib.parse import urlsplit

import certifi
from dotenv import dotenv_values
from PIL import Image, ImageDraw
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, DBAPIError
from sqlalchemy.orm import sessionmaker

# A importação das configurações da aplicação carrega o .env padrão.
AMBIENTE_INICIAL = dict(os.environ)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import Settings, database_url
from app.models import (
    Alcada, Concessionaria, Documento, Localidade, PerfilProcessamento, Prefixo,
    RegraCalculo, UnidadeConsumidora, Usuario, UsuarioPrefixo,
)
from app.models.auth_demo import CredencialDemo
from app.processing.storage import get_document_storage
from app.schemas.leitura_documental import ContextoDocumental, LeituraDocumental
from app.services.auth_demo import funcoes_operacionais, hash_secret, verify_secret
from app.services.exceptions import DocumentStorageError
from app.services.interpretacao_documental import InterpretacaoDocumentalService
from app.services.jornada_demo import JornadaDemoService

INICIO = date(2026, 1, 1)
ORIGEM = 'seed_publicacao_demo_v2'
BANCO_REMOTO = 'bb_contas_ia_demo'
BUCKET_DEMO = 'bb-contas-demo'
REVISAO_DEMO = '3e9d7b41c6a2'
HOSTS_LOCAIS = {'localhost', '127.0.0.1', '::1'}
# Código COMPE do BCB sem o zero de preenchimento, posição de 26/11/2026.
# O código IBGE identifica o município; as cinco agências do DF ficam em Brasília.
AGENCIAS = {
    'PE': (
        ('0325', 'Recife', '2611606', 'Dantas Barreto'),
        ('0821', 'Paulista', '2610707', 'Paulista'),
        ('2365', 'Olinda', '2609600', 'Olinda'),
        ('0159', 'Caruaru', '2604106', 'Caruaru'),
        ('0963', 'Petrolina', '2611101', 'Petrolina'),
    ),
    'DF': (
        ('1003', 'Brasília', '5300108', 'Asa Norte 504'),
        ('1004', 'Brasília', '5300108', 'Asa Sul 507'),
        ('1419', 'Brasília', '5300108', 'Lago Norte'),
        ('3413', 'Brasília', '5300108', 'Brasília Shopping'),
        ('3380', 'Brasília', '5300108', 'Sudoeste 105'),
    ),
    'MG': (
        ('0033', 'Belo Horizonte', '3106200', 'Belo Horizonte'),
        ('0098', 'Uberlândia', '3170206', 'Uberlândia'),
        ('3139', 'Juiz de Fora', '3136702', 'Halfeld'),
        ('0104', 'Montes Claros', '3143302', 'Montes Claros'),
        ('0372', 'Divinópolis', '3122306', 'Divinópolis'),
    ),
    'GO': (
        ('1610', 'Goiânia', '5208707', 'Avenida Goiás'),
        ('0324', 'Anápolis', '5201108', 'Anápolis'),
        ('1452', 'Aparecida de Goiânia', '5201405', 'Aparecida de Goiânia'),
        ('0221', 'Rio Verde', '5218805', 'Rio Verde'),
        ('0941', 'Luziânia', '5212501', 'Luziânia'),
    ),
    'SP': (
        ('0018', 'São Paulo', '3550308', 'São Paulo'),
        ('1227', 'Campinas', '3509502', 'Bonfim'),
        ('0004', 'Santos', '3548500', 'Santos'),
        ('0028', 'Ribeirão Preto', '3543402', 'Ribeirão Preto'),
        ('1512', 'Sorocaba', '3552205', 'Sorocaba Norte'),
    ),
    'AM': (
        ('0002', 'Manaus', '1302603', 'Manaus'),
        ('0333', 'Parintins', '1303403', 'Parintins'),
        ('0326', 'Itacoatiara', '1301902', 'Itacoatiara'),
        ('0577', 'Tefé', '1304203', 'Tefé'),
        ('0818', 'Manacapuru', '1302504', 'Manacapuru'),
    ),
    'PA': (
        ('0003', 'Belém', '1501402', 'Presidente Vargas'),
        ('1436', 'Ananindeua', '1500800', 'Ananindeua'),
        ('0130', 'Santarém', '1506807', 'Santarém'),
        ('0565', 'Marabá', '1504208', 'Marabá'),
        ('0708', 'Castanhal', '1502400', 'Castanhal'),
    ),
    'BA': (
        ('0006', 'Salvador', '2927408', 'Salvador'),
        ('0041', 'Feira de Santana', '2910800', 'Feira de Santana'),
        ('0188', 'Vitória da Conquista', '2933307', 'Vitória da Conquista'),
        ('0019', 'Ilhéus', '2913606', 'Ilhéus'),
        ('0069', 'Juazeiro', '2918407', 'Juazeiro'),
    ),
    'PR': (
        ('0009', 'Curitiba', '4106902', 'Praça Tiradentes-PR'),
        ('0108', 'Londrina', '4113700', 'Calçadão'),
        ('0352', 'Maringá', '4115200', 'Maringá'),
        ('0531', 'Cascavel', '4104808', 'Cascavel'),
        ('0030', 'Ponta Grossa', '4119905', 'Ponta Grossa'),
    ),
    'RS': (
        ('0367', 'Porto Alegre', '4314902', 'Farrapos'),
        ('2884', 'Pelotas', '4314407', 'Três Vendas'),
        ('0126', 'Santa Maria', '4316907', 'Santa Maria'),
        ('0089', 'Caxias do Sul', '4305108', 'Caxias do Sul'),
        ('2692', 'Passo Fundo', '4314100', 'Passo Fundo'),
    ),
}
REGIOES = {
    'AM': 'Norte', 'PA': 'Norte', 'PE': 'Nordeste', 'BA': 'Nordeste',
    'GO': 'Centro-Oeste', 'DF': 'Centro-Oeste', 'SP': 'Sudeste', 'MG': 'Sudeste',
    'PR': 'Sul', 'RS': 'Sul',
}
TOTAL_FATURAS = 4 * sum(map(len, AGENCIAS.values()))
LOTE_MAXIMO = 100
LOTE_PADRAO = 20
UFS_EXPANSAO = {'AM', 'PA', 'BA', 'PR', 'RS'}


def codigos(*ufs):
    return tuple(f'{uf}-{numero}' for uf in ufs for numero, *_ in AGENCIAS[uf])


PERFIS = {
    'DEMO-marcos': ('Marcos Oliveira', 'Gerente', 'checker', codigos('SP'), '10000'),
    'DEMO-barbara': ('Bárbara Almeida', 'Gerente regional', 'checker', codigos(*AGENCIAS), '10000'),
    'DEMO-luiz': ('Luiz Fernando', 'Assistente administrativo', 'maker', codigos('PE', 'MG', 'SP', 'BA', 'PR', 'RS'), None),
    'DEMO-camila': ('Camila Rocha', 'Assistente administrativo', 'maker', codigos('DF', 'GO', 'AM', 'PA'), None),
    'DEMO-rafael': ('Rafael Costa', 'Gerente regional', 'checker', codigos('MG', 'GO'), '10000'),
    'DEMO-fernanda': ('Fernanda Lima', 'Gerente', 'checker', codigos('PE'), '10000'),
    'DEMO-pedro': ('Pedro Martins', 'Gerente com alçada reduzida', 'checker', codigos('PE')[:1], '10'),
}
RESPONSAVEIS = {
    'PE': ('DEMO-luiz', 'DEMO-fernanda'),
    'DF': ('DEMO-camila', 'DEMO-barbara'),
    'MG': ('DEMO-luiz', 'DEMO-rafael'),
    'GO': ('DEMO-camila', 'DEMO-rafael'),
    'SP': ('DEMO-luiz', 'DEMO-marcos'),
    'AM': ('DEMO-camila', 'DEMO-barbara'),
    'PA': ('DEMO-camila', 'DEMO-barbara'),
    'BA': ('DEMO-luiz', 'DEMO-barbara'),
    'PR': ('DEMO-luiz', 'DEMO-barbara'),
    'RS': ('DEMO-luiz', 'DEMO-barbara'),
}


class ErroSeed(RuntimeError):
    pass


def garantir(session, model, chave, **campos):
    registro = session.scalars(select(model).filter_by(**chave)).one_or_none()
    if registro is None:
        registro = model(**chave, **campos)
        session.add(registro)
        session.flush()
    elif any(getattr(registro, k) != v for k, v in campos.items()):
        raise ErroSeed(f'Cadastro existente incompatível em {model.__name__}. Dados preservados.')
    return registro


def verificar_expansao(session, acessos):
    """Confere o cadastro existente e retorna os vínculos que podem ser inseridos."""
    prefixos = {p.codigo_prefixo: p for p in session.scalars(select(Prefixo))}
    usuarios = {u.matricula: u for u in session.scalars(select(Usuario).where(
        Usuario.matricula.in_(PERFIS)))}
    if set(usuarios) != set(PERFIS) or acessos is None:
        raise ErroSeed('Expansão exige os sete usuários existentes e o arquivo privado de acessos.')
    novos = set()
    for matricula, (nome, cargo, funcao, siglas, limite) in PERFIS.items():
        user = usuarios[matricula]
        operacionais = funcoes_operacionais(user)
        esperadas = {funcao}
        if funcao not in operacionais or not operacionais <= esperadas | (
                {'maker'} if funcao == 'checker' else set()):
            raise ErroSeed(f'Funções incompatíveis para {matricula}.')
        principal = prefixos.get(siglas[0])
        alcada = user.alcada
        if (not principal or user.id_prefixo != principal.id_prefixo
                or (user.nome, user.cargo, user.situacao) != (nome, cargo, 'ativo')
                or (limite is None and alcada is not None)
                or (limite is not None and (alcada is None
                    or alcada.nome_nivel != f'Publicação DEMO {limite}'
                    or alcada.limite_financeiro != Decimal(limite)
                    or alcada.data_inicio_vigencia != INICIO
                    or alcada.data_fim_vigencia is not None))):
            raise ErroSeed(f'Cadastro ou alçada incompatível para {matricula}.')
        cred = session.get(CredencialDemo, user.id_usuario)
        valores = acessos[matricula]
        if not cred or not (verify_secret(valores['senha'], cred.senha_hash)
                            and verify_secret(valores['segundo_fator'], cred.fator_hash)):
            raise ErroSeed(f'Credenciais existentes incompatíveis para {matricula}.')
        vinculos = {v.id_prefixo: v for v in user.vinculos_prefixos}
        for i, sigla in enumerate(siglas):
            prefixo = prefixos.get(sigla)
            vinculo = vinculos.get(prefixo.id_prefixo) if prefixo else None
            if vinculo is None and prefixo is None and sigla[:2] in UFS_EXPANSAO:
                if matricula not in RESPONSAVEIS[sigla[:2]] or i == 0:
                    raise ErroSeed(f'Vínculo novo não necessário para {matricula}/{sigla}.')
                novos.add((matricula, sigla))
            elif vinculo is None or not vinculo.ativo or vinculo.principal != (i == 0):
                raise ErroSeed(f'Vínculo existente incompatível para {matricula}/{sigla}.')
    for uf, (maker, checker) in RESPONSAVEIS.items():
        if (maker == checker or 'maker' not in funcoes_operacionais(usuarios[maker])
                or 'checker' not in funcoes_operacionais(usuarios[checker])):
            raise ErroSeed(f'Segregação Maker–Checker inválida para {uf}.')
    return usuarios, novos


def provisionar(session, acessos):
    prefixos, usuarios, concessionarias = {}, {}, {}
    expansao = session.scalar(select(Usuario.id_usuario).where(
        Usuario.matricula.in_(PERFIS)).limit(1)) is not None
    if expansao:
        usuarios, novos_vinculos = verificar_expansao(session, acessos)
    for uf, agencias in AGENCIAS.items():
        for numero, municipio, ibge, nome in agencias:
            codigo = f'{uf}-{numero}'
            local = garantir(session, Localidade, {'codigo_localidade': ibge},
                             estado=uf, municipio=municipio, regiao=REGIOES[uf])
            prefixos[codigo] = garantir(session, Prefixo, {'codigo_prefixo': codigo},
                                       nome=nome, tipo_prefixo='agencia', situacao='ativo',
                                       id_localidade=local.id_localidade)
    for tipo, cnpj in [('agua', '00000000000980'), ('energia', '00000000000981')]:
        concessionaria = garantir(session, Concessionaria, {'cnpj': cnpj},
                                  razao_social=f'FORNECEDORA FICTICIA {tipo.upper()} DEMO',
                                  tipo_servico=tipo, ativo=True)
        concessionarias[tipo] = concessionaria
        regra = garantir(session, RegraCalculo, {'nome_regra': f'Publicação DEMO {tipo}', 'versao': '1'},
                         categoria=tipo, situacao='ativa', data_inicio_vigencia=INICIO)
        for sigla, prefixo in prefixos.items():
            garantir(session, UnidadeConsumidora,
                     {'id_concessionaria': concessionaria.id_concessionaria,
                      'unidade_consumidora': unidade(sigla, tipo)},
                     id_prefixo=prefixo.id_prefixo, ativo=True, endereco_referencia='Endereço fictício DEMO')
            garantir(session, PerfilProcessamento, {'id_prefixo': prefixo.id_prefixo, 'tipo_servico': tipo},
                     id_regra=regra.id_regra, id_concessionaria=concessionaria.id_concessionaria,
                     estrategia='VALOR_INTEGRAL' if tipo == 'agua' else 'COEFICIENTE',
                     parametros={} if tipo == 'agua' else {'coeficiente': '1.10'},
                     situacao='ativo', data_inicio_vigencia=INICIO)
    if expansao:
        for matricula, sigla in sorted(novos_vinculos):
            session.add(UsuarioPrefixo(id_usuario=usuarios[matricula].id_usuario,
                        id_prefixo=prefixos[sigla].id_prefixo, ativo=True, principal=False))
        session.flush()
        return prefixos, usuarios, concessionarias
    for matricula, (nome, cargo, funcao, siglas, limite) in PERFIS.items():
        alcada = None
        if limite is not None:
            alcada = garantir(session, Alcada, {'nome_nivel': f'Publicação DEMO {limite}'},
                              limite_financeiro=Decimal(limite),
                              data_inicio_vigencia=INICIO)
        user = garantir(session, Usuario, {'matricula': matricula}, nome=nome, cargo=cargo, funcao=funcao, situacao='ativo',
                        id_prefixo=prefixos[siglas[0]].id_prefixo, id_alcada=alcada.id_alcada if alcada else None)
        usuarios[matricula] = user
        for i, sigla in enumerate(siglas):
            garantir(session, UsuarioPrefixo, {'id_usuario': user.id_usuario,
                     'id_prefixo': prefixos[sigla].id_prefixo}, ativo=True, principal=i == 0)
        atuais = session.scalars(select(UsuarioPrefixo).where(
            UsuarioPrefixo.id_usuario == user.id_usuario, UsuarioPrefixo.ativo.is_(True))).all()
        if {v.id_prefixo for v in atuais} != {prefixos[s].id_prefixo for s in siglas}:
            raise ErroSeed('Usuário DEMO existente com vínculos externos ao seed.')
        valores = acessos[matricula]
        cred = session.get(CredencialDemo, user.id_usuario)
        if cred is None:
            session.add(CredencialDemo(id_usuario=user.id_usuario, senha_hash=hash_secret(valores['senha']),
                                       fator_hash=hash_secret(valores['segundo_fator'])))
        elif not (verify_secret(valores['senha'], cred.senha_hash)
                  and verify_secret(valores['segundo_fator'], cred.fator_hash)):
            raise ErroSeed('As credenciais existentes não correspondem ao arquivo informado.')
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


def popular(session, acessos, storage, arquivos, limite=TOTAL_FATURAS):
    session.info['ufs_documentais'] = tuple(AGENCIAS)
    prefixos, usuarios, fornecedoras = provisionar(session, acessos)
    jornada = JornadaDemoService(session)
    leitura_service = InterpretacaoDocumentalService(session)
    existentes = set(session.scalars(select(Documento.origem).where(
        Documento.origem.startswith(f'{ORIGEM}:', autoescape=True))))
    salvar = storage.save_new if storage.provider == 'r2' else storage.save
    total = 0
    # Preserve a ordem das agências originais: o índice compõe a competência da fatura.
    for indice, (codigo, prefixo) in enumerate(prefixos.items()):
        uf = prefixo.localidade.estado
        maker, checker = (usuarios[m] for m in RESPONSAVEIS[uf])
        mk = ContextoDocumental(id_usuario=maker.id_usuario, id_prefixo=prefixo.id_prefixo)
        ck = ContextoDocumental(id_usuario=checker.id_usuario, id_prefixo=prefixo.id_prefixo)
        for deslocamento, tipo in enumerate(('agua', 'energia', 'agua', 'energia')):
            mes = (indice + 3 * deslocamento) % 12 + 1
            origem = f'{ORIGEM}:{codigo}:{mes:02}:{tipo}'
            if origem in existentes:
                continue
            if total == limite:
                return total
            concessionaria = fornecedoras[tipo]
            energia = tipo == 'energia'
            leitura = LeituraDocumental(
                tipo_documento='ENERGIA' if energia else 'AGUA', concessionaria=concessionaria.razao_social,
                numero_documento=f'FICTICIA-{codigo}-{mes:02}-{tipo.upper()}',
                unidade_consumidora=unidade(codigo, tipo), competencia=f'2026-{mes:02}',
                municipio=prefixo.localidade.municipio, uf=uf, endereco_unidade='Endereço fictício DEMO',
                data_emissao=date(2026, mes, 5), data_vencimento=date(2026, mes, 25),
                valor_total=Decimal((440 if energia else 170) + mes * 19 + indice * 7) + Decimal('0.35'),
                consumo=Decimal((350 if energia else 13) + mes * (11 if energia else 2) + indice),
                unidade_consumo='kWh' if energia else 'm3',
            )
            key = salvar(imagem(leitura), 'fatura-ficticia.png', 'image/png')
            arquivos.append(key)
            doc = Documento(tipo_documento=leitura.tipo_documento, formato='png', origem=origem,
                            data_recebimento=datetime.now(timezone.utc).replace(tzinfo=None),
                            caminho_arquivo=key, storage_key=key, storage_provider=storage.provider,
                            id_prefixo_contexto=mk.id_prefixo, id_usuario_contexto=mk.id_usuario)
            session.add(doc)
            session.flush()
            leitura_service.registrar(doc.id_documento, leitura, mk, commit=False)
            jornada.confirmar(doc.id_documento, mk, {}, True, commit=False)
            jornada.calcular(doc.id_documento, mk, commit=False, demo=True)
            jornada.decidir(doc.id_documento, ck, 'aprovado', 'Fatura fictícia de demonstração', commit=False)
            total += 1
    return total


def abrir_privado(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid()):
            raise ErroSeed('Use arquivos privados regulares, do usuário atual, com modo 0600.')
        return os.fdopen(fd, encoding='utf-8')
    except BaseException:
        os.close(fd)
        raise


def credenciais(path, *, criar):
    try:
        with abrir_privado(path) as source:
            acessos = json.load(source)
    except FileNotFoundError:
        if not path.parent.is_dir() or not os.access(path.parent, os.W_OK | os.X_OK):
            raise ErroSeed('O diretório do arquivo de acessos deve existir e permitir gravação.') from None
        if not criar:
            return None
        acessos = {m: dict(senha=secrets.token_urlsafe(24), segundo_fator=f'{secrets.randbelow(10**8):08}')
                   for m in PERFIS}
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as target:
                json.dump(acessos, target, indent=2)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
    except (OSError, ValueError):
        raise ErroSeed('Não foi possível ler o arquivo privado de acessos.') from None
    if (not isinstance(acessos, dict) or set(acessos) != PERFIS.keys()
            or any(not isinstance(v, dict) or set(v) != {'senha', 'segundo_fator'}
                   or not all(isinstance(campo, str) and campo for campo in v.values())
                   for v in acessos.values())):
        raise ErroSeed('Arquivo de acessos incompatível com os perfis do seed.')
    return acessos


def configurar(args):
    if args.arquivo_ambiente is None:
        env = AMBIENTE_INICIAL
    else:
        try:
            with abrir_privado(args.arquivo_ambiente) as source:
                env = dotenv_values(stream=source, interpolate=False)
        except (OSError, ValueError):
            raise ErroSeed('Não foi possível ler o arquivo privado de ambiente.') from None
    try:
        url = make_url(database_url(env.get('DATABASE_URL') or ''))
    except (ArgumentError, ValueError, TypeError):
        raise ErroSeed('DATABASE_URL inválida.') from None
    if (env.get('DEMO_MODE') != 'true' or url.drivername != 'postgresql+psycopg'
            or not url.host or not url.database or not url.database.endswith('_demo')):
        raise ErroSeed('Informe DATABASE_URL PostgreSQL dedicada e DEMO_MODE=true.')
    if (set(url.query) - {'sslmode', 'sslrootcert', 'channel_binding'}
            or any(not isinstance(value, str) or not value for value in url.query.values())
            or any(os.environ.get(k) for k in ('PGHOSTADDR', 'PGSERVICE', 'PGSERVICEFILE', 'PGOPTIONS'))):
        raise ErroSeed('Use host explícito e somente parâmetros TLS na URL.')
    remoto = url.host not in HOSTS_LOCAIS
    if remoto:
        host_neon = re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)*\.neon\.tech', url.host)
        if (url.database != BANCO_REMOTO or not host_neon
                or url.query.get('sslmode') != 'verify-full'
                or not url.username or not url.password or args.arquivo_ambiente is None
                or args.confirmar_remoto != f'{url.host}/{url.database}'
                or AMBIENTE_INICIAL.get('BB_SEED_REMOTO_DEDICADO') != 'true'):
            raise ErroSeed('Neon exige autorização dedicada, confirmação HOST/BANCO, '
                           'bb_contas_ia_demo, arquivo privado e sslmode=verify-full.')
        url = url.update_query_dict({
            'sslrootcert': url.query.get('sslrootcert', certifi.where()),
            'gssencmode': 'disable',
        })
    elif args.confirmar_remoto is not None:
        raise ErroSeed('A confirmação remota exige uma conexão Neon.')
    try:
        config = Settings(env)
    except (ValueError, AttributeError, TypeError):
        raise ErroSeed('Configuração do ambiente DEMO inválida ou incompleta.') from None
    if remoto:
        endpoint = urlsplit(config.r2_endpoint)
        if (config.document_storage_provider != 'r2' or config.r2_bucket != BUCKET_DEMO
                or not re.fullmatch(r'[a-f0-9]{32}\.r2\.cloudflarestorage\.com', endpoint.netloc)):
            raise ErroSeed(f'Neon DEMO exige R2 privado no bucket {BUCKET_DEMO} e endpoint de conta Cloudflare.')
    return url, config, remoto


def verificar_banco(session, banco):
    if session.scalar(text('SELECT current_database()')) != banco:
        raise ErroSeed('O banco conectado difere do banco autorizado.')
    revisoes = set(session.scalars(text('SELECT version_num FROM public.alembic_version')))
    if revisoes != {REVISAO_DEMO}:
        raise ErroSeed(f'O banco DEMO deve estar na revisão {REVISAO_DEMO}.')


def verificar_carga_anterior(session):
    if session.scalar(select(Prefixo.id_prefixo).where(
            Prefixo.codigo_prefixo.in_(('REC-DEMO', 'PAU-DEMO'))).limit(1)) is not None:
        raise ErroSeed('Carga anterior de publicação encontrada. Use uma base DEMO limpa e migrada.')


def executar(sessoes, url, storage, args):
    arquivos = []
    commit_iniciado = False
    try:
        with sessoes.begin() as session:
            if args.dry_run:
                session.execute(text('SET TRANSACTION READ ONLY'))
            session.execute(text('SET LOCAL search_path TO public, pg_temp'))
            verificar_banco(session, url.database)
            if args.dry_run:
                verificar_carga_anterior(session)
                acessos = credenciais(args.arquivo_acessos, criar=False)
                if getattr(args, 'validar_expansao', False):
                    _, vinculos = verificar_expansao(session, acessos)
                    print(f'Expansão validada: {len(vinculos)} vínculos necessários em '
                          f'{len({sigla for _, sigla in vinculos})} prefixos novos.')
                return None
            # A trava serializa o seed até o commit ou rollback, inclusive a criação dos acessos.
            session.execute(text('SELECT pg_advisory_xact_lock(83329501)'))
            verificar_carga_anterior(session)
            acessos = credenciais(args.arquivo_acessos, criar=True)
            total = popular(session, acessos, storage, arquivos, args.tamanho_lote)
            session.flush()
            commit_iniciado = True
        return total
    except BaseException as exc:
        sqlstate = getattr(exc.orig, 'sqlstate', None) if isinstance(exc, DBAPIError) else None
        rejeitado = sqlstate and sqlstate.startswith(('23', '40')) and sqlstate != '40003'
        if commit_iniciado and not rejeitado:
            for key in arquivos:
                print(f'Commit sem confirmação; arquivo preservado para conferência: {key}', file=sys.stderr)
        else:
            for key in reversed(arquivos):
                try:
                    storage.delete(key)
                except Exception:
                    print(f'Falha ao remover arquivo criado pelo seed: {key}', file=sys.stderr)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ambiente-demo', action='store_true', required=True)
    parser.add_argument('--arquivo-ambiente', type=Path, help='Arquivo dotenv privado (0600)')
    parser.add_argument('--arquivo-acessos', type=Path, required=True)
    parser.add_argument('--confirmar-remoto', metavar='HOST/BANCO')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--validar-expansao', action='store_true',
                        help='Valida credenciais e vínculos da expansão em transação somente leitura')
    parser.add_argument('--tamanho-lote', type=int, default=LOTE_PADRAO, metavar='N',
                        help=f'Máximo de faturas novas nesta execução (1 a {LOTE_MAXIMO}, padrão {LOTE_PADRAO})')
    args = parser.parse_args(argv)
    if args.validar_expansao and not args.dry_run:
        parser.error('--validar-expansao exige --dry-run.')
    if not 1 <= args.tamanho_lote <= LOTE_MAXIMO:
        parser.error(f'--tamanho-lote deve estar entre 1 e {LOTE_MAXIMO}.')

    try:
        url, config, _ = configurar(args)
        storage = get_document_storage(configuration=config)
        engine = create_engine(url, hide_parameters=True, isolation_level='READ COMMITTED',
                               connect_args={'connect_timeout': 10})
        try:
            total = executar(sessionmaker(bind=engine, autoflush=False), url, storage, args)
        finally:
            engine.dispose()
    except (ErroSeed, DocumentStorageError) as exc:
        parser.exit(1, f'{exc}\n')
    except Exception as exc:
        parser.exit(1, f'Seed interrompido ({type(exc).__name__}). Confira a configuração e o estado da operação.\n')
    if args.dry_run:
        destino_storage = f'R2 ({storage.bucket})' if storage.provider == 'r2' else storage.provider
        print(f'Dry-run concluído em {url.host}/{url.database}. Storage {destino_storage} validado localmente.')
    else:
        print(f'{total} faturas fictícias criadas. Acessos no arquivo privado informado.')


if __name__ == '__main__':
    main()
