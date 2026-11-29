"""Consultas gerenciais da jornada, limitadas ao prefixo autorizado."""
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.api import EntityNotFoundRoute
from app.api.dependencies import get_db, get_contexto_operacional
from app.models import ExtracaoInteligente, Usuario
from app.services.contexto_operacional import ContextoOperacionalService
from app.services.jornada_demo import evento
from app.services.validacao_documental import TIPOS, normalizar, politica_revisao

router = APIRouter(tags=['Relatórios'], route_class=EntityNotFoundRoute)


ESTADOS_FATURA = {
    'processamento_concluido': 'em_processamento',
    'confirmada_checker': 'validada',
    'rejeitada_checker': 'revisao_necessaria',
    'em_revisao': 'revisao_necessaria',
}


def registros(session, prefixos, somente_aprovadas=False):
    por_prefixo = {p.id_prefixo: p for p in prefixos}
    estados = ['confirmada_checker'] if somente_aprovadas else ESTADOS_FATURA.keys()
    extractions = session.scalars(select(ExtracaoInteligente).options(
        selectinload(ExtracaoInteligente.documento), selectinload(ExtracaoInteligente.dados_extraidos)).where(
        ExtracaoInteligente.id_prefixo_contexto.in_(por_prefixo),
        ExtracaoInteligente.situacao_validacao.in_(estados)).order_by(
        ExtracaoInteligente.id_extracao.desc()))
    rows, vistos = [], set()
    for e in extractions:
        if e.id_documento in vistos:
            continue
        vistos.add(e.id_documento)
        prefix = por_prefixo[e.id_prefixo_contexto]
        decision = evento(e, 'DECISAO_CHECKER')
        calc = (evento(e, 'CALCULO_DEMO') or {}).get('calculo', {})
        if e.situacao_validacao == 'confirmada_checker' and decision and decision.get('calculo'):
            calc = decision['calculo']
        if somente_aprovadas and (not decision or decision.get('decisao') != 'aprovado' or not calc):
            continue
        fields = {f.campo_identificado: f.valor_validado or f.valor_normalizado or f.valor_extraido
                  for f in e.dados_extraidos}
        if e.situacao_validacao == 'confirmada_checker' and decision:
            fields.update({f['campo']: f['valor'] for f in decision.get('campos', [])})
        category = TIPOS.get(normalizar(fields.get('tipo_documento') or ''))
        if category not in {'agua', 'energia'}:
            continue
        maker_id = e.documento.id_usuario_contexto
        maker = session.get(Usuario, maker_id) if maker_id else None
        final = decision if e.situacao_validacao == 'confirmada_checker' and decision else {}
        valor_calculado = calc.get('valor_calculado')
        valor_original = fields.get('valor_original')
        local = prefix.localidade
        rows.append(dict(id_fatura=e.id_documento, tipo=category, competencia=fields.get('competencia') or '',
            id_prefixo=prefix.id_prefixo, prefixo=prefix.codigo_prefixo, agencia=prefix.codigo_prefixo,
            nome=prefix.nome, regiao=local.regiao or '', estado=local.estado, cidade=local.codigo_localidade,
            valor=valor_calculado or valor_original, valor_original=valor_original, valor_calculado=valor_calculado,
            consumo=fields.get('consumo'), unidade_consumo='kWh' if category == 'energia' else 'm³',
            status=ESTADOS_FATURA[e.situacao_validacao], solicitado_por=maker.nome if maker else '',
            confirmado_por=final.get('usuario_nome', ''), data_confirmacao=final.get('data'),
            atualizado_em=(e.historico_validacao_documental or [{}])[-1].get('data') or e.data_processamento.isoformat(),
            data_envio=next((h.get('data') for h in e.historico_validacao_documental or []
                             if h.get('evento') in {'ENVIADO_MAKER', 'ENVIADO_PARA_VALIDACAO'}), None),
            bloqueada=politica_revisao(e)['bloqueia_calculo'],
            devolucoes=sum(h.get('evento') == 'DECISAO_CHECKER' and h.get('decisao') == 'rejeitado'
                           for h in e.historico_validacao_documental or []),
            uf=str(fields.get('uf') or '').upper(), data_vencimento=fields.get('data_vencimento') or None))
    return sorted(rows, key=lambda r: r['data_confirmacao'] or r['atualizado_em'], reverse=True)


def aprovadas(session, contexto, id_prefixo=None, tipo=None, data_inicio=None, data_fim=None):
    prefix = ContextoOperacionalService(session).resolver(
        contexto.id_usuario, id_prefixo if id_prefixo is not None else contexto.id_prefixo)
    return [r for r in registros(session, [prefix], somente_aprovadas=True)
            if (not tipo or r['tipo'] == tipo)
            and (not data_inicio or r['competencia'] >= data_inicio.strftime('%Y-%m'))
            and (not data_fim or r['competencia'] <= data_fim.strftime('%Y-%m'))]


@router.get('/faturas')
def faturas(session=Depends(get_db), contexto=Depends(get_contexto_operacional)):
    prefix = ContextoOperacionalService(session).resolver(contexto.id_usuario, contexto.id_prefixo)
    return registros(session, [prefix])


@router.get('/relatorios/resumo')
def resumo(id_prefixo: int | None = None, tipo: Literal['agua', 'energia'] | None = None,
           data_inicio: date | None = None, data_fim: date | None = None,
           session=Depends(get_db), contexto=Depends(get_contexto_operacional)):
    if data_inicio and data_fim and data_inicio > data_fim:
        raise HTTPException(422, 'O início do período deve ser anterior ao fim')
    rows = aprovadas(session, contexto, id_prefixo, tipo, data_inicio, data_fim)
    monthly, prefixes = {}, {}
    total = Decimal(0)
    energy = water = Decimal(0)
    for r in rows:
        value, consumption = Decimal(r['valor']), numero(r['consumo'])
        total += value
        if r['tipo'] == 'energia': energy += consumption
        else: water += consumption
        bucket = monthly.setdefault(r['competencia'], dict(competencia=r['competencia'], valor=Decimal(0), energia=Decimal(0), agua=Decimal(0)))
        bucket['valor'] += value
        bucket[r['tipo']] += consumption
        prefixes[r['prefixo']] = prefixes.get(r['prefixo'], Decimal(0)) + value
    return dict(valor_total=total, quantidade=len(rows), energia=energy, agua=water,
                mensal=[monthly[k] for k in sorted(monthly)], prefixos=[dict(prefixo=k, valor=v) for k,v in prefixes.items()])


MESES = ('Jan', 'Fev', 'Mar', 'Abr', 'Mai', 'Jun', 'Jul', 'Ago', 'Set', 'Out', 'Nov', 'Dez')


def numero(value):
    try:
        result = Decimal(str(value))
        return result if result.is_finite() else Decimal(0)
    except InvalidOperation:
        return Decimal(0)


def competencia(value):
    try:
        return date.fromisoformat(f'{value}-01')
    except (TypeError, ValueError):
        return None


def mes_deslocado(value, offset):
    year, month = divmod(max(12, value.year * 12 + value.month - 1 + offset), 12)
    return date(year, month + 1, 1)


def rotulo(value):
    return MESES[value.month - 1]


def chave_mes(value):
    return value.isoformat()[:7]


def escopo(session, contexto, id_prefixo=None):
    service = ContextoOperacionalService(session)
    if id_prefixo is not None:
        return [service.resolver(contexto.id_usuario, id_prefixo)]
    return service.ativos(contexto.id_usuario)


def opcoes(prefixos, rows):
    meses = sorted({d for row in rows if (d := competencia(row['competencia']))})
    regioes, estados, cidades, agencias, supers, dirs = {}, {}, {}, {}, {}, {}
    for p in prefixos:
        local = p.localidade
        if local.regiao:
            regioes[local.regiao] = dict(id=local.regiao, nome=local.regiao)
        estados[local.estado] = dict(id=local.estado, nome=local.estado, regiao=local.regiao or '')
        cidades[local.codigo_localidade] = dict(id=local.codigo_localidade, nome=local.municipio, estado=local.estado)
        agencias[p.codigo_prefixo] = dict(id=p.codigo_prefixo, nome=p.nome, cidade=local.codigo_localidade)
        for parent, target in ((p.superintendencia, supers), (p.diretoria, dirs)):
            if parent:
                target[parent.codigo_prefixo] = dict(pfx=parent.codigo_prefixo, nome=parent.nome)
    return dict(meses=[dict(id=chave_mes(d), curto=rotulo(d), longo=f'{rotulo(d)}/{d.year}') for d in meses],
                anos=sorted({str(d.year) for d in meses}), dataMin=meses[0].isoformat() if meses else '',
                dataMax=(mes_deslocado(meses[-1], 1) - timedelta(days=1)).isoformat() if meses else '',
                regioes=list(regioes.values()), estados=list(estados.values()), cidades=list(cidades.values()),
                agencias=list(agencias.values()), superintendencias=list(supers.values()), diretorias=list(dirs.values()))


@router.get('/relatorios/financeiros/filtros')
@router.get('/relatorios/consumo/filtros')
def filtros_relatorios(id_prefixo: int | None = None, session=Depends(get_db), contexto=Depends(get_contexto_operacional)):
    prefixos = escopo(session, contexto, id_prefixo)
    return opcoes(prefixos, registros(session, prefixos))


class Consulta:
    def __init__(self, periodo_tipo: Literal['mes', 'ano', 'intervalo'] = 'mes',
                 mes: str | None = None, ano: int | None = None,
                 data_inicio: date | None = None, data_fim: date | None = None,
                 regiao: str = '', estado: str = '', cidade: str = '', agencia: str = '',
                 conta: Literal['agua', 'energia'] | None = None,
                 superintendencia: str = '', diretoria: str = '', id_prefixo: int | None = None):
        if periodo_tipo == 'intervalo' and data_inicio and data_fim and data_inicio <= data_fim:
            inicio, fim = data_inicio.replace(day=1), data_fim.replace(day=1)
        elif periodo_tipo == 'ano' and ano is not None and 2 <= ano <= 9998:
            inicio, fim = date(ano, 1, 1), date(ano, 12, 1)
        elif periodo_tipo == 'mes' and (inicio := competencia(mes or chave_mes(date.today()))):
            fim = inicio
        else:
            raise HTTPException(422, 'Período inválido')
        if inicio.year < 2 or fim.year > 9998 or (fim.year - inicio.year) * 12 + fim.month - inicio.month > 120:
            raise HTTPException(422, 'Período fora dos limites do relatório')
        self.inicio, self.fim = inicio, fim
        self.id_prefixo = id_prefixo
        self.locais = dict(regiao=regiao, estado=estado, cidade=cidade, agencia=agencia)
        self.conta = conta
        self.superintendencia, self.diretoria = superintendencia, diretoria

    def prefixos(self, session, contexto):
        return [p for p in escopo(session, contexto, self.id_prefixo) if all(
            not filtro or filtro == valor for filtro, valor in (
                (self.superintendencia, p.superintendencia.codigo_prefixo if p.superintendencia else ''),
                (self.diretoria, p.diretoria.codigo_prefixo if p.diretoria else '')))]

    def corresponde(self, row):
        return (not self.conta or row['tipo'] == self.conta) and all(
            not filtro or row[chave] == filtro for chave, filtro in self.locais.items())


def no_periodo(rows, inicio, fim):
    return [r for r in rows if chave_mes(inicio) <= r['competencia'] <= chave_mes(fim)]


def totais(rows):
    energia = sum((numero(r['valor_calculado']) for r in rows if r['tipo'] == 'energia'), Decimal(0))
    agua = sum((numero(r['valor_calculado']) for r in rows if r['tipo'] == 'agua'), Decimal(0))
    return dict(energia=energia, agua=agua, total=energia + agua, faturas=len(rows),
                original=sum((numero(r['valor_original']) for r in rows), Decimal(0)))


def indicador(valor, anterior):
    return dict(valor=valor, anterior=anterior,
                variacao=round((valor - anterior) * 100 / anterior, 1) if anterior else None)


@router.get('/relatorios/financeiros')
def financeiro(filtro: Consulta = Depends(), session=Depends(get_db), contexto=Depends(get_contexto_operacional)):
    prefixos = filtro.prefixos(session, contexto)
    rows = [r for r in registros(session, prefixos) if filtro.corresponde(r) and competencia(r['competencia'])]
    aprovadas = [r for r in rows if r['status'] == 'validada']
    inicio, fim = filtro.inicio, filtro.fim
    atuais = no_periodo(aprovadas, inicio, fim)
    todas = no_periodo(rows, inicio, fim)
    meses = (fim.year - inicio.year) * 12 + fim.month - inicio.month + 1
    anteriores = no_periodo(aprovadas, mes_deslocado(inicio, -meses), mes_deslocado(inicio, -1))
    atual, anterior = totais(atuais), totais(anteriores)
    kpis = {k: indicador(v, anterior[k] if anteriores else None) for k, v in atual.items()}
    if filtro.conta:
        kpis['agua' if filtro.conta == 'energia' else 'energia'] = None
    evolucao = []
    for offset in range(1 - max(meses, 6), 1):
        d = mes_deslocado(fim, offset)
        evolucao.append(dict(mes=chave_mes(d), rotulo=rotulo(d), **totais(no_periodo(aprovadas, d, d))))
    locais = filtro.locais
    nivel = 'agencia' if locais['agencia'] or locais['cidade'] else 'cidade' if locais['estado'] else 'estado' if locais['regiao'] else 'regiao'
    options = opcoes(prefixos, ())
    colecoes = dict(agencia='agencias', cidade='cidades', estado='estados', regiao='regioes')

    def agrupar(chave):
        grupos = {}
        for row in atuais:
            grupos.setdefault(row[chave], []).append(row)
        nomes = {item['id']: item['nome'] for item in options[colecoes[chave]]}
        return sorted((dict(id=k, nome=nomes.get(k) or 'Não informada', **totais(v))
                       for k, v in grupos.items()), key=lambda item: item['total'], reverse=True)
    prazos = [(datetime.fromisoformat(r['data_confirmacao']) - datetime.fromisoformat(r['data_envio'])).total_seconds() / 3600
              for r in atuais if r['data_confirmacao'] and r['data_envio']]
    return dict(kpis=kpis, evolucao=evolucao, porLocal=dict(nivel=nivel, itens=agrupar(nivel)),
                ranking=agrupar('agencia'), situacoes={s: sum(r['status'] == s for r in todas) for s in ESTADOS_FATURA.values()},
                devolucoes=sum(r['devolucoes'] for r in todas),
                bloqueadas=sum(r['bloqueada'] for r in todas),
                horasAteAprovacao=sum(prazos) / len(prazos) if prazos else None)


@router.get('/relatorios/consumo')
def consumo(filtro: Consulta = Depends(), session=Depends(get_db), contexto=Depends(get_contexto_operacional)):
    prefixos = filtro.prefixos(session, contexto)
    por_codigo = {p.codigo_prefixo: p for p in prefixos}
    rows = no_periodo([r for r in registros(session, prefixos, somente_aprovadas=True) if filtro.corresponde(r) and competencia(r['competencia'])],
                      filtro.inicio, filtro.fim)
    totais_consumo = dict(agua=Decimal(0), energia=Decimal(0))
    linhas = {}
    for row in rows:
        p = por_codigo[row['prefixo']]
        key = (p.codigo_prefixo, row['competencia'])
        if key not in linhas:
            ano, mes = map(int, row['competencia'].split('-'))
            sup, dir_ = p.superintendencia, p.diretoria
            linhas[key] = dict(prefixo=p.codigo_prefixo, nome=p.nome, ano=ano, mes=mes,
                valores=dict(agua=Decimal(0), energia=Decimal(0)),
                superPfx=sup.codigo_prefixo if sup else '', superNome=sup.nome if sup else '',
                dirPfx=dir_.codigo_prefixo if dir_ else '', dirNome=dir_.nome if dir_ else '',
                atualizadoEm=row['data_confirmacao'][:10], responsavel=row['confirmado_por'])
        total = numero(row['consumo'])
        linhas[key]['valores'][row['tipo']] += total
        totais_consumo[row['tipo']] += total
    return dict(totais=totais_consumo, linhas=list(linhas.values()))
