"""Notificações da jornada e recibos de leitura por usuário e prefixo."""
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.services.auth_demo import is_checker
from app.api.dependencies import get_contexto_operacional, get_db
from app.models import ExtracaoInteligente, NotificacaoLida, Usuario
from app.services.jornada_demo import evento, JornadaDemoService
from app.services.contexto_operacional import ContextoOperacionalService, escopo_documentos

router = APIRouter(prefix='/notificacoes', tags=['Notificações'])


def aviso_vencimento(e, leituras):
    campo = next((f for f in e.dados_extraidos if f.campo_identificado == 'data_vencimento'), None)
    if not campo:
        return None
    try:
        prazo = date.fromisoformat(campo.valor_validado or campo.valor_normalizado or campo.valor_extraido)
    except (TypeError, ValueError):
        return None
    inicio = prazo - timedelta(days=5) if prazo.toordinal() > 5 else prazo
    hoje = datetime.now(timezone.utc).date()
    if hoje < inicio:
        return None
    chave = f'vencimento-{e.id_extracao}-{prazo.isoformat()}'
    criada = max(inicio, e.data_processamento.date())
    return dict(id=chave, tipo='vencimento', titulo='Fatura vencida' if prazo < hoje else 'Vencimento próximo',
                detalhe=f'Fatura #{e.id_documento} · {prazo:%d/%m/%Y}', faturaId=e.id_documento,
                criadaEm=datetime.combine(criada, time.min, tzinfo=timezone.utc).isoformat(),
                lida=chave in leituras)


def notificacoes(session, contexto):
    usuario = session.get(Usuario, contexto.id_usuario)
    checker = is_checker(usuario, session)
    ids = [p.id_prefixo for p in ContextoOperacionalService(session).prefixos(contexto)]
    leituras = set(session.scalars(select(NotificacaoLida.evento).where(
        NotificacaoLida.id_usuario == contexto.id_usuario, NotificacaoLida.id_prefixo.in_(ids))))
    rows = []
    jornada = JornadaDemoService(session)
    for e in session.scalars(select(ExtracaoInteligente).where(
            ExtracaoInteligente.id_prefixo_contexto.in_(ids),
            ExtracaoInteligente.documento.has(escopo_documentos(ids, contexto.id_usuario)))):
        inicio = len(rows)
        maker = e.documento.id_usuario_contexto == contexto.id_usuario
        if not (checker or maker):
            continue
        calculo = (evento(e, 'CALCULO_DEMO') if e.situacao_validacao == 'processamento_concluido'
                   and evento(e, 'ENVIADO_PARA_VALIDACAO') else None)
        em_aberto = calculo or (maker and e.situacao_validacao in {'rejeitada_checker', 'em_revisao'}
                                 and evento(e, 'DECISAO_CHECKER'))
        if em_aberto and (aviso := aviso_vencimento(e, leituras)):
            rows.append(aviso)
        for i, h in enumerate(e.historico_validacao_documental or []):
            if h == calculo and checker and jornada.pode_decidir(e.documento, contexto):
                tipo, titulo, detalhe = 'conferir', 'Fatura pronta para conferência', ''
            elif maker and h.get('evento') == 'DECISAO_CHECKER':
                devolvida = h.get('decisao') == 'rejeitado'
                tipo = 'devolvida' if devolvida else 'autorizada'
                titulo = 'Fatura devolvida' if devolvida else 'Fatura autorizada'
                detalhe = h.get('motivo', '')
            else:
                continue
            chave = f'{e.id_extracao}-{i}'
            rows.append(dict(id=chave, tipo=tipo, titulo=titulo, detalhe=detalhe or f'Fatura #{e.id_documento}',
                             faturaId=e.id_documento, criadaEm=h['data'], lida=chave in leituras))
        for row in rows[inicio:]:
            row["id_prefixo"] = e.id_prefixo_contexto
    return sorted(rows, key=lambda row: row['criadaEm'], reverse=True)


@router.get('')
def listar(session=Depends(get_db), contexto=Depends(get_contexto_operacional)):
    return notificacoes(session, contexto)


def marcar(session, contexto, ids):
    for row in ids:
        id_, prefix_id = row["id"], row["id_prefixo"]
        try:
            with session.begin_nested():
                session.add(NotificacaoLida(id_usuario=contexto.id_usuario, id_prefixo=prefix_id, evento=id_))
                session.flush()
        except IntegrityError:
            if session.get(NotificacaoLida, (contexto.id_usuario, prefix_id, id_)) is None:
                raise
    session.commit()


@router.patch('/{id_}/lida', status_code=204)
def marcar_uma(id_: str, session=Depends(get_db), contexto=Depends(get_contexto_operacional)):
    row = next((row for row in notificacoes(session, contexto) if row['id'] == id_), None)
    if row is None:
        raise HTTPException(404, 'Notificação não encontrada')
    if not row['lida']:
        marcar(session, contexto, [row])


@router.post('/marcar-lidas', status_code=204)
def marcar_todas(session=Depends(get_db), contexto=Depends(get_contexto_operacional)):
    marcar(session, contexto, [row for row in notificacoes(session, contexto) if not row['lida']])
