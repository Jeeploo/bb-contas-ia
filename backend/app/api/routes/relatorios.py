"""Consultas gerenciais globais para sessões autenticadas."""
import csv
from io import StringIO
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import selectinload
from app.api import EntityNotFoundRoute
from app.api.dependencies import get_db
from app.models import Aprovacao, Calculo, ContaConsumo, Documento, ExtracaoInteligente, OrdemPagamento, Prefixo
from app.services.jornada_demo import evento
from app.services.validacao_documental import TIPOS, normalizar, politica_revisao

router = APIRouter(tags=['Relatórios'], route_class=EntityNotFoundRoute)


ESTADOS_FATURA = {
    'processamento_concluido': 'em_processamento',
    'confirmada_checker': 'validada',
    'rejeitada_checker': 'revisao_necessaria',
    'em_revisao': 'revisao_necessaria',
    'revisao_cadastral_pendente': 'revisao_necessaria',
    'cancelada': 'cancelada',
    'rejeitada': 'rejeitada',
}


def registros(session, prefixos, *, incluir_sem_prefixo=False):
    por_prefixo = {p.id_prefixo: p for p in prefixos}
    contas = select(ContaConsumo).options(
        selectinload(ContaConsumo.concessionaria),
        selectinload(ContaConsumo.calculos).selectinload(Calculo.ordens)
        .selectinload(OrdemPagamento.aprovacoes).selectinload(Aprovacao.usuario),
    ).where(ContaConsumo.id_prefixo.in_(por_prefixo))
    por_conta = {c.id_conta: c for c in session.scalars(contas)}
    documentos = select(Documento).options(
        selectinload(Documento.usuario_contexto),
        selectinload(Documento.extracoes).selectinload(ExtracaoInteligente.dados_extraidos),
    ).where(or_(
        Documento.conta.has(ContaConsumo.id_prefixo.in_(por_prefixo)),
        Documento.id_prefixo_contexto.in_(por_prefixo),
        Documento.id_prefixo_contexto.is_(None) & Documento.id_conta.is_(None) if incluir_sem_prefixo else False,
    ))
    rows, contas_vistas = [], set()
    for documento in session.scalars(documentos):
        conta = por_conta.get(documento.id_conta)
        prefix = por_prefixo.get(conta.id_prefixo if conta else documento.id_prefixo_contexto)
        if documento.id_conta is not None and conta is None:
            continue
        if not prefix and (not incluir_sem_prefixo or documento.id_prefixo_contexto is not None or conta):
            continue
        extraction = max(documento.extracoes, key=lambda e: e.id_extracao, default=None)
        if not extraction and not conta:
            continue
        if conta:
            contas_vistas.add(conta.id_conta)
        if extraction and any(h.get('evento') in {'CALCULO_DEMO', 'DECISAO_CHECKER'}
                              for h in extraction.historico_validacao_documental or []):
            rows.append(linha(prefix, conta, documento, extraction))
        elif conta and ordem_recente(conta):
            rows.append(linha(prefix, conta, documento, extraction))
    for conta in por_conta.values():
        if conta.id_conta not in contas_vistas and ordem_recente(conta):
            rows.append(linha(por_prefixo[conta.id_prefixo], conta))
    # Uma conta pode ter vários documentos. Prioriza a decisão aprovada, depois a versão mais recente.
    rows.sort(key=lambda r: (r['status'] == 'validada', r['data_confirmacao'] or r['atualizado_em']), reverse=True)
    result, vistos = [], set()
    for row in rows:
        key = row.pop('_chave')
        if key not in vistos:
            vistos.add(key)
            result.append(row)
    return sorted(result, key=lambda r: r['data_confirmacao'] or r['atualizado_em'], reverse=True)


def ordem_recente(conta):
    return max((ordem for c in conta.calculos for ordem in c.ordens),
               key=lambda ordem: ordem.id_ordem, default=None)


def ultima_aprovacao(conta):
    return max((a for c in conta.calculos for ordem in c.ordens for a in ordem.aprovacoes
                if a.decisao in {'aprovado', 'rejeitado'}),
               key=lambda a: (a.data_hora, a.id_aprovacao), default=None)


def linha(prefix, conta, documento=None, extraction=None):
    history = extraction.historico_validacao_documental or [] if extraction else []
    status = extraction.situacao_validacao if extraction else conta.situacao
    if conta and conta.situacao == 'cancelada':
        status = 'cancelada'
    decision = evento(extraction, 'DECISAO_CHECKER') if extraction else None
    final = decision if status == 'confirmada_checker' and decision and decision.get('decisao') == 'aprovado' else {}
    calc = final.get('calculo') or ((evento(extraction, 'CALCULO_DEMO') or {}).get('calculo', {}) if extraction else {})
    if conta and not decision and not calc and status != 'cancelada':
        legacy = ultima_aprovacao(conta)
        ordem = legacy.ordem if legacy else ordem_recente(conta)
        if ordem:
            status = ordem.situacao
            calc = {'valor_calculado': ordem.calculo.valor_calculado}
            if legacy and status != 'cancelada':
                status = 'confirmada_checker' if legacy.decisao == 'aprovado' else 'rejeitada'
                if legacy.decisao == 'aprovado':
                    final = {'usuario_nome': legacy.usuario.nome, 'data': legacy.data_hora.isoformat()}
    fields = {f.campo_identificado: f.valor_validado or f.valor_normalizado or f.valor_extraido
              for f in extraction.dados_extraidos} if extraction else {}
    fields.update({f['campo']: f['valor'] for f in final.get('campos', [])})
    category = TIPOS.get(normalizar(fields.get('tipo_documento') or '')) or (conta.categoria if conta else '')
    original = fields.get('valor_original') or (str(conta.valor_original) if conta else None)
    calculated = calc.get('valor_calculado')
    local = prefix.localidade if prefix else None
    concessionaria = conta.concessionaria.razao_social if conta and conta.concessionaria else ''
    if not concessionaria and extraction:
        concessionaria = (extraction.evidencias_validacao_documental or {}).get('nome_concessionaria') or fields.get('concessionaria') or ''
    atualizado = (history[-1].get('data') if history else None) or (
        extraction.data_processamento.isoformat() if extraction else
        documento.data_recebimento.isoformat() if documento else conta.data_vencimento.isoformat())
    return dict(
        _chave=('conta', conta.id_conta) if conta else ('documento', documento.id_documento),
        id_fatura=documento.id_documento if documento else f'conta-{conta.id_conta}',
        tipo=category, competencia=fields.get('competencia') or (conta.competencia if conta else ''),
        id_prefixo=prefix.id_prefixo if prefix else None, prefixo=prefix.codigo_prefixo if prefix else '',
        agencia=prefix.codigo_prefixo if prefix else '', nome=prefix.nome if prefix else '',
        regiao=local.regiao or '' if local else '', estado=local.estado if local else str(fields.get('uf') or '').upper(),
        cidade=local.codigo_localidade if local else '', concessionaria=concessionaria,
        valor=calculated if calculated is not None else original, valor_original=original,
        valor_calculado=calculated, consumo=fields.get('consumo') or (conta.consumo if conta else None),
        unidade_consumo={'energia': 'kWh', 'agua': 'm³'}.get(category, ''),
        status=ESTADOS_FATURA.get(status, 'em_processamento'),
        # A devolução do Checker permite correção. A rejeição de ordem é definitiva.
        status_operacional=status,
        solicitado_por=documento.usuario_contexto.nome if documento and documento.usuario_contexto else '',
        confirmado_por=final.get('usuario_nome', ''), data_confirmacao=final.get('data'),
        atualizado_em=atualizado,
        data_envio=next((h.get('data') for h in history
                         if h.get('evento') in {'ENVIADO_MAKER', 'ENVIADO_PARA_VALIDACAO'}), None),
        bloqueada=politica_revisao(extraction)['bloqueia_calculo'] if extraction else False,
        devolucoes=sum(h.get('evento') == 'DECISAO_CHECKER' and h.get('decisao') == 'rejeitado' for h in history),
        uf=local.estado if local else str(fields.get('uf') or '').upper(),
        data_vencimento=fields.get('data_vencimento') or (conta.data_vencimento.isoformat() if conta else None),
    )


@router.get('/faturas')
def faturas(session=Depends(get_db)):
    return registros(session, escopo(session), incluir_sem_prefixo=True)


@router.get('/relatorios/resumo')
def resumo(id_prefixo: int | None = None, tipo: Literal['agua', 'energia'] | None = None,
           data_inicio: date | None = None, data_fim: date | None = None,
           session=Depends(get_db)):
    if data_inicio and data_fim and data_inicio > data_fim:
        raise HTTPException(422, 'O início do período deve ser anterior ao fim')
    rows = [r for r in registros(session, escopo(session, id_prefixo)) if r['status'] == 'validada'
            and (not tipo or r['tipo'] == tipo)
            and (not data_inicio or r['competencia'] >= chave_mes(data_inicio))
            and (not data_fim or r['competencia'] <= chave_mes(data_fim))]
    monthly, prefixes = {}, {}
    total = Decimal(0)
    energy = water = Decimal(0)
    for r in rows:
        value, consumption = numero(r['valor_calculado']), numero(r['consumo'])
        total += value
        if r['tipo'] == 'energia': energy += consumption
        elif r['tipo'] == 'agua': water += consumption
        bucket = monthly.setdefault(r['competencia'], dict(competencia=r['competencia'], valor=Decimal(0), energia=Decimal(0), agua=Decimal(0)))
        bucket['valor'] += value
        if r['tipo'] in {'energia', 'agua'}:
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


def escopo(session, id_prefixo=None):
    query = select(Prefixo).options(
        selectinload(Prefixo.localidade), selectinload(Prefixo.superintendencia), selectinload(Prefixo.diretoria))
    if id_prefixo is not None:
        query = query.where(Prefixo.id_prefixo == id_prefixo)
    return list(session.scalars(query.order_by(Prefixo.id_prefixo)))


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
                concessionarias=sorted({row['concessionaria'] for row in rows if row['concessionaria']}),
                dataMax=(mes_deslocado(meses[-1], 1) - timedelta(days=1)).isoformat() if meses else '',
                regioes=list(regioes.values()), estados=list(estados.values()), cidades=list(cidades.values()),
                agencias=list(agencias.values()), superintendencias=list(supers.values()), diretorias=list(dirs.values()))


@router.get('/relatorios/financeiros/filtros')
@router.get('/relatorios/consumo/filtros')
def filtros_relatorios(id_prefixo: int | None = None, session=Depends(get_db)):
    prefixos = escopo(session, id_prefixo)
    return opcoes(prefixos, registros(session, prefixos, incluir_sem_prefixo=id_prefixo is None))


class Consulta:
    def __init__(self, periodo_tipo: Literal['todos', 'mes', 'ano', 'intervalo'] | None = None,
                 mes: str | None = None, ano: int | None = None,
                 data_inicio: date | None = None, data_fim: date | None = None,
                 regiao: str = '', estado: str = '', cidade: str = '', agencia: str = '',
                 conta: Literal['agua', 'energia'] | None = None,
                 superintendencia: str = '', diretoria: str = '', id_prefixo: int | None = None,
                 concessionaria: str = '', situacao: Literal['em_processamento', 'revisao_necessaria', 'validada', 'cancelada', 'rejeitada'] | None = None,
                 competencia_fatura: str | None = None):
        periodo_tipo = periodo_tipo or ('intervalo' if data_inicio or data_fim else 'mes' if mes else 'ano' if ano else 'todos')
        if periodo_tipo == 'todos':
            inicio = fim = None
        elif periodo_tipo == 'intervalo' and data_inicio and data_fim and data_inicio <= data_fim:
            inicio, fim = data_inicio.replace(day=1), data_fim.replace(day=1)
        elif periodo_tipo == 'ano' and ano is not None and 2 <= ano <= 9998:
            inicio, fim = date(ano, 1, 1), date(ano, 12, 1)
        elif periodo_tipo == 'mes' and (inicio := competencia(mes or chave_mes(date.today()))):
            fim = inicio
        else:
            raise HTTPException(422, 'Período inválido')
        if inicio and (inicio.year < 2 or fim.year > 9998):
            raise HTTPException(422, 'Período fora dos limites do relatório')
        self.inicio, self.fim = inicio, fim
        self.id_prefixo = id_prefixo
        self.locais = dict(regiao=regiao, estado=estado, cidade=cidade, agencia=agencia)
        if competencia_fatura and not competencia(competencia_fatura):
            raise HTTPException(422, 'Competência inválida')
        self.conta = conta
        self.concessionaria, self.situacao, self.competencia = concessionaria, situacao, competencia_fatura
        self.superintendencia, self.diretoria = superintendencia, diretoria

    def prefixos(self, session):
        return [p for p in escopo(session, self.id_prefixo) if all(
            not filtro or filtro == valor for filtro, valor in (
                (self.superintendencia, p.superintendencia.codigo_prefixo if p.superintendencia else ''),
                (self.diretoria, p.diretoria.codigo_prefixo if p.diretoria else '')))]

    def corresponde(self, row):
        return (not self.conta or row['tipo'] == self.conta) and all(
            not filtro or row[chave] == filtro for chave, filtro in (
                ('concessionaria', self.concessionaria), ('status', self.situacao), ('competencia', self.competencia)
            )) and all(
            not filtro or row[chave] == filtro for chave, filtro in self.locais.items())


def no_periodo(rows, inicio, fim):
    if inicio is None:
        return rows
    return [r for r in rows if chave_mes(inicio) <= r['competencia'] <= chave_mes(fim)]


def totais(rows):
    energia = sum((numero(r['valor_calculado']) for r in rows if r['tipo'] == 'energia'), Decimal(0))
    agua = sum((numero(r['valor_calculado']) for r in rows if r['tipo'] == 'agua'), Decimal(0))
    return dict(energia=energia, agua=agua, total=energia + agua, faturas=len(rows),
                original=sum((numero(r['valor_original']) for r in rows), Decimal(0)))


def instante(value):
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def indicador(valor, anterior):
    return dict(valor=valor, anterior=anterior,
                variacao=round((valor - anterior) * 100 / anterior, 1) if anterior else None)


def consultar(session, filtro, prefixos):
    incluir_sem_prefixo = filtro.id_prefixo is None and not (filtro.superintendencia or filtro.diretoria)
    return [r for r in registros(session, prefixos, incluir_sem_prefixo=incluir_sem_prefixo) if filtro.corresponde(r)]


def consumo_aprovado(row):
    return (row['status'] == 'validada' and row['tipo'] in {'agua', 'energia'}
            and bool(row['id_prefixo']) and competencia(row['competencia']) is not None)


@router.get('/relatorios/exportacao')
def exportacao(somente_consumo: bool = False, filtro: Consulta = Depends(), session=Depends(get_db)):
    rows = no_periodo(consultar(session, filtro, filtro.prefixos(session)), filtro.inicio, filtro.fim)
    if somente_consumo:
        rows = [r for r in rows if consumo_aprovado(r)]
    campos = ('id_fatura', 'competencia', 'uf', 'prefixo', 'concessionaria', 'tipo', 'status',
              'valor_original', 'valor_calculado', 'consumo', 'unidade_consumo')
    output = StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow(campos)
    for row in rows:
        # Campos textuais podem vir de documentos. Neutraliza fórmulas em planilhas.
        writer.writerow(["'" + value if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')) else value
                         for campo in campos for value in [row[campo]]])
    return Response('\ufeff' + output.getvalue(), media_type='text/csv',
                    headers={'Content-Disposition': 'attachment; filename="faturas.csv"'})


@router.get('/relatorios/financeiros')
def financeiro(filtro: Consulta = Depends(), session=Depends(get_db)):
    prefixos = filtro.prefixos(session)
    rows = consultar(session, filtro, prefixos)
    aprovadas = [r for r in rows if r['status'] == 'validada']
    inicio, fim = filtro.inicio, filtro.fim
    atuais = no_periodo(aprovadas, inicio, fim)
    todas = no_periodo(rows, inicio, fim)
    anteriores = []
    if inicio:
        meses = (fim.year - inicio.year) * 12 + fim.month - inicio.month + 1
        anteriores = no_periodo(aprovadas, mes_deslocado(inicio, -meses), mes_deslocado(inicio, -1))
    atual, anterior = totais(atuais), totais(anteriores)
    kpis = {k: indicador(v, anterior[k] if anteriores else None) for k, v in atual.items()}
    if filtro.conta:
        kpis['agua' if filtro.conta == 'energia' else 'energia'] = None
    grupos_mensais = {}
    for row in aprovadas:
        if d := competencia(row['competencia']):
            grupos_mensais.setdefault(d, []).append(row)
    meses_grafico = sorted(grupos_mensais) if fim is None else [
        mes_deslocado(fim, offset) for offset in range(1 - max(meses, 6), 1)]
    evolucao = [dict(mes=chave_mes(d), rotulo=rotulo(d), **totais(grupos_mensais.get(d, [])))
                for d in meses_grafico]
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
    prazos = [(instante(r['data_confirmacao']) - instante(r['data_envio'])).total_seconds() / 3600
              for r in atuais if r['data_confirmacao'] and r['data_envio']]
    return dict(kpis=kpis, evolucao=evolucao, porLocal=dict(nivel=nivel, itens=agrupar(nivel)),
                ranking=agrupar('agencia'), situacoes={s: sum(r['status'] == s for r in todas) for s in ESTADOS_FATURA.values()},
                devolucoes=sum(r['devolucoes'] for r in todas),
                bloqueadas=sum(r['bloqueada'] for r in todas),
                horasAteAprovacao=sum(prazos) / len(prazos) if prazos else None)


@router.get('/relatorios/consumo')
def consumo(filtro: Consulta = Depends(), session=Depends(get_db)):
    prefixos = filtro.prefixos(session)
    por_codigo = {p.codigo_prefixo: p for p in prefixos}
    rows = no_periodo([r for r in consultar(session, filtro, prefixos) if consumo_aprovado(r)],
                      filtro.inicio, filtro.fim)
    totais_consumo = dict(agua=Decimal(0), energia=Decimal(0))
    linhas = {}
    por_local = {'regiao': {}, 'estado': {}}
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
                atualizadoEm=(row['data_confirmacao'] or row['atualizado_em'])[:10], responsavel=row['confirmado_por'])
        total = numero(row['consumo'])
        linhas[key]['valores'][row['tipo']] += total
        totais_consumo[row['tipo']] += total
        for nivel, grupos in por_local.items():
            local = row[nivel]
            grupo = grupos.setdefault(local, dict(agua=Decimal(0), energia=Decimal(0)))
            grupo[row['tipo']] += total
    comparativos = {
        nivel: [dict(nome=nome or 'Não informada', **valores) for nome, valores in sorted(grupos.items())]
        for nivel, grupos in por_local.items()
    }
    return dict(totais=totais_consumo, linhas=list(linhas.values()), comparativos=comparativos)
