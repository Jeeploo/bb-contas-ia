"""Jornada documental DEMO persistida no histórico existente, sem cadastros fictícios."""
from datetime import date, datetime, timezone
from decimal import Decimal
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from app.models import Documento, ExtracaoInteligente, Usuario, Alcada, Calculo, Prefixo
from app.services.contexto_operacional import ContextoOperacionalService, escopo_documentos
from app.services.validacao_documental import ValidacaoDocumentalService, politica_revisao, TIPOS, normalizar
from app.services.calculo_contextual import CalculoContextualService
from app.services.auth_demo import is_presenter
from app.schemas.leitura_inteligente import ProcessamentoInteligenteRead
from app.services.exceptions import (ContextoOperacionalError, EntityNotFoundError,
    SelfApprovalNotAllowedError, InsufficientApprovalLimitError)


def evento(extraction, name):
    history = extraction.historico_validacao_documental or []
    if name in ('CALCULO_DEMO', 'ENVIADO_PARA_VALIDACAO'):
        for h in reversed(history):
            if h.get('evento') == 'CORRIGIDO_MAKER':
                return None
            if h.get('evento') == name:
                return h
        return None
    return next((h for h in reversed(history) if h.get('evento') == name), None)


def registrar(extraction, name, **data):
    if name in EVENTOS_MAKER or name in {'RASCUNHO_SALVO', 'CANCELADO_MAKER'}:
        data['papel'] = 'maker'
    if data.get('id_usuario'):
        from sqlalchemy.orm import object_session
        session = object_session(extraction)
        user = session.get(Usuario, data['id_usuario']) if session else None
        data['usuario_nome'] = user.nome if user else ''
    extraction.historico_validacao_documental = [*(extraction.historico_validacao_documental or []),
        dict(evento=name, data=datetime.now(timezone.utc).isoformat(), **data)]


EVENTOS_MAKER = {
    'ENVIADO_MAKER', 'ENVIADO_PARA_VALIDACAO', 'REENVIADO', 'CORRIGIDO_MAKER',
    'CALCULO_DEMO', 'CONCESSIONARIA_ASSOCIADA', 'PREFIXO_CONFIRMADO',
}


def participantes_maker(documentos):
    ids = set()
    for document in documentos:
        ids.add(document.id_usuario_contexto)
        for extraction in document.extracoes:
            ids.add(extraction.id_usuario_contexto)
            for entry in extraction.historico_validacao_documental or []:
                if entry.get('evento') in EVENTOS_MAKER:
                    ids.add(entry.get('id_usuario'))
                ids.add((entry.get('evidencias') or {}).get('id_usuario'))
    return {str(id_) for id_ in ids if id_ is not None}


def impedido_de_decidir(documento, user_id):
    documentos = documento.conta.documentos if documento.conta else [documento]
    return str(user_id) in participantes_maker(documentos)


class JornadaDemoService:
    def __init__(self, session):
        self.session = session

    def pode_decidir(self, document, contexto):
        if not impedido_de_decidir(document, contexto.id_usuario):
            return True
        return self.apresentacao(document, contexto)

    def apresentacao(self, document, contexto):
        # A exceção só vale para faturas preparadas pela própria conta de apresentação.
        return (document.id_usuario_contexto == contexto.id_usuario
                and self.session.info.get('auth_scope', ((), None))[1] == contexto.id_usuario
                and is_presenter(self.session, self.session.get(Usuario, contexto.id_usuario)))

    def obter(self, document_id, contexto):
        document = self.session.scalar(select(Documento).where(Documento.id_documento == document_id)
                                       .with_for_update().execution_options(populate_existing=True))
        if document is None:
            raise EntityNotFoundError('Documento', document_id)
        prefix = ContextoOperacionalService(self.session).para_documento(contexto, document)
        extraction = self.session.scalar(select(ExtracaoInteligente).where(
            ExtracaoInteligente.id_documento == document_id).order_by(ExtracaoInteligente.id_extracao.desc())
            .limit(1).with_for_update().execution_options(populate_existing=True))
        return document, extraction, prefix

    def calculo_persistido(self, document, extraction):
        if extraction is None:
            return None
        if extraction.situacao_validacao == 'rejeitada_checker' or evento(extraction, 'CORRIGIDO_MAKER') and not evento(extraction, 'CALCULO_DEMO'):
            return None
        snapshot = evento(extraction, 'CALCULO_DEMO')
        if snapshot:
            return snapshot['calculo']
        # Recupera também resultados do caminho anterior, vinculados à extração exata.
        if document.id_conta is not None:
            calculations = self.session.scalars(select(Calculo).where(
                Calculo.id_conta == document.id_conta, Calculo.situacao == 'validado').order_by(Calculo.id_calculo.desc()))
            for calculation in calculations:
                if (calculation.memoria_calculo or {}).get('id_extracao') == extraction.id_extracao:
                    from app.schemas.calculo import CalculoRead
                    return CalculoRead.model_validate(calculation).model_dump(mode='json')
        return None

    def resposta(self, document, extraction):
        prefix_id = document.conta.id_prefixo if document.conta else document.id_prefixo_contexto
        prefix = self.session.get(Prefixo, prefix_id) if prefix_id is not None else None
        maker = self.session.get(Usuario, document.id_usuario_contexto) if document.id_usuario_contexto else None
        return dict(prefixo=prefix.codigo_prefixo if prefix else '', maker=maker.nome if maker else '', documento=document, processamento=ProcessamentoInteligenteRead(documento=document, extracao=extraction,
                campos_encontrados=extraction.dados_extraidos, itens_encontrados=extraction.itens_extraidos,
                confianca_geral=extraction.nivel_confianca, situacao=extraction.situacao_validacao,
                metadados_ia=extraction.metadados_ia or {}) if extraction else None,
            calculo=self.calculo_persistido(document, extraction))

    def retomar(self, contexto):
        ids = [p.id_prefixo for p in ContextoOperacionalService(self.session).prefixos(contexto)]
        documents = self.session.scalars(select(Documento).options(selectinload(Documento.extracoes)).where(
            Documento.id_usuario_contexto == contexto.id_usuario,
            escopo_documentos(ids, contexto.id_usuario)).order_by(Documento.id_documento.desc())).all()
        documentos_atuais = [
            (doc, max(doc.extracoes, key=lambda e: e.id_extracao, default=None)) for doc in documents
        ]
        documentos_atuais.sort(key=lambda row: not (
            row[1] and row[1].situacao_validacao in {'rejeitada_checker', 'em_revisao'}))
        for document, extraction in documentos_atuais:
            if document.origem == 'upload_encerrado':
                return dict(documento=None, processamento=None, calculo=None)
            if extraction and extraction.situacao_validacao == 'cancelada':
                continue
            # Encerrar a jornada visual nunca apaga o documento nem volta a jornadas anteriores.
            history = extraction.historico_validacao_documental if extraction else []
            closed = max((i for i,h in enumerate(history) if h.get('evento') == 'NOVA_FATURA'), default=-1)
            active = max((i for i,h in enumerate(history) if h.get('evento') in ('CORRIGIDO_MAKER', 'CALCULO_DEMO') or h.get('evento') == 'DECISAO_CHECKER' and h.get('decisao') == 'rejeitado'), default=-1)
            if closed >= 0 and closed > active:
                return dict(documento=None, processamento=None, calculo=None)
            if extraction and extraction.evidencias_validacao_documental.get('versao_validador', 0) < 3:
                ValidacaoDocumentalService(self.session).revalidar(extraction)
                self.session.commit()
            return self.resposta(document, extraction)
        return dict(documento=None, processamento=None, calculo=None)

    def calcular(self, document_id, contexto, *, commit=True, demo=None):
        try:
            document, extraction, prefix = self.obter(document_id, contexto)
            if extraction and extraction.situacao_validacao in {'rejeitada_checker', 'cancelada'}:
                raise ContextoOperacionalError('Corrija e reenvie a fatura antes de calcular')
            if prefix is None:
                raise ContextoOperacionalError('Confirme o prefixo da fatura antes de calcular')
            if extraction is None or not evento(extraction, 'ENVIADO_PARA_VALIDACAO'):
                raise ContextoOperacionalError('Envie o documento para validação antes do cálculo')
            existing = evento(extraction, 'CALCULO_DEMO')
            if not existing and document.id_usuario_contexto != contexto.id_usuario:
                raise ContextoOperacionalError('Somente o Maker responsável pode calcular')
            if existing:
                return existing['calculo']
            ValidacaoDocumentalService(self.session).revalidar(extraction)
            if politica_revisao(extraction)['bloqueia_calculo']:
                raise ContextoOperacionalError('Documento possui erro bloqueante')
            if any(f.situacao_validacao != 'validada' for f in extraction.dados_extraidos):
                raise ContextoOperacionalError('Confirme todos os dados documentais')
            values = extraction.evidencias_validacao_documental['dados_identificados']
            from app.core.config import settings
            base, rule, memory = CalculoContextualService(self.session).executar(extraction, prefix,
                TIPOS[normalizar(values['tipo_documento'])], extraction.evidencias_validacao_documental.get('id_concessionaria'),
                demo=settings.demo_mode if demo is None else demo)
            memory['pendencias'] = politica_revisao(extraction)['pendencias']
            calculation = dict(id_extracao=extraction.id_extracao, id_conta=document.id_conta,
                id_regra=rule.id_regra if rule else None, data_calculo=datetime.now(timezone.utc).isoformat(),
                valor_inicial=str(base), valor_calculado=memory['resultado'],
                memoria_calculo=memory, situacao='validado', origem='documental_demo')
            registrar(extraction, 'CALCULO_DEMO', calculo=calculation, id_usuario=contexto.id_usuario)
            extraction.situacao_validacao = 'processamento_concluido'
            if document.conta:
                document.conta.situacao = 'pronta_checker'
            if commit:
                self.session.commit()
            else:
                self.session.flush()
            return calculation
        except Exception:
            self.session.rollback()
            raise

    def confirmar(self, document_id, contexto, valores, enviar, *, prefix_id=None, commit=True):
        from app.schemas.dado_extraido import DadoExtraidoValidacao
        from app.schemas.item_extraido import ItemExtraidoValidacao
        from app.services.dado_extraido import DadoExtraidoService
        from app.services.item_extraido import ItemExtraidoService
        from app.services.validacao_documental import encaminhar_revisao
        from app.services.conta_consumo import ContaConsumoService
        try:
            document, extraction, vinculado = self.obter(document_id, contexto)
            if document.id_usuario_contexto != contexto.id_usuario:
                raise ContextoOperacionalError('Somente o Maker responsável pode corrigir')
            if extraction and extraction.situacao_validacao == 'rejeitada_checker':
                registrar(extraction, 'CORRIGIDO_MAKER', id_usuario=contexto.id_usuario)
                extraction.situacao_validacao = 'em_revisao'
            if extraction is None or extraction.situacao_validacao == 'cancelada' or evento(extraction, 'CALCULO_DEMO'):
                raise ContextoOperacionalError('Documento sem leitura editável')
            if prefix_id is not None:
                prefix = ContextoOperacionalService(self.session).resolver(contexto.id_usuario, prefix_id)
                if document.conta and document.conta.id_prefixo != prefix.id_prefixo:
                    raise ContextoOperacionalError('Prefixo diferente do vínculo da conta')
                if evento(extraction, 'ENVIADO_PARA_VALIDACAO') and extraction.id_prefixo_contexto != prefix.id_prefixo:
                    raise ContextoOperacionalError('Prefixo da fatura já encaminhada para validação')
                if document.id_prefixo_contexto != prefix.id_prefixo:
                    document.id_prefixo_contexto = extraction.id_prefixo_contexto = prefix.id_prefixo
                    registrar(extraction, 'PREFIXO_CONFIRMADO', id_usuario=contexto.id_usuario, id_prefixo=prefix.id_prefixo)
            if extraction.id_prefixo_contexto is None and vinculado:
                extraction.id_prefixo_contexto = vinculado.id_prefixo
            if enviar and extraction.id_prefixo_contexto is None:
                raise ContextoOperacionalError('Confirme um prefixo autorizado antes de enviar ao Checker')
            for field in extraction.dados_extraidos:
                key = 'd' + str(field.id_dado_extraido)
                data = DadoExtraidoValidacao(**({'valor_validado': valores[key]} if key in valores else
                    {'valor_validado': field.valor_validado} if field.valor_validado is not None else {}))
                DadoExtraidoService(self.session).validar(field.id_dado_extraido, data, defer=True)
            for item in extraction.itens_extraidos:
                key = 'i' + str(item.id_item_extraido)
                data = ItemExtraidoValidacao(**({'valor_validado': valores[key]} if key in valores else
                    {'valor_validado': item.valor_validado} if item.valor_validado is not None else {}))
                ItemExtraidoService(self.session).validar(item.id_item_extraido, data, defer=True)
            if enviar:
                registrar(extraction, 'REENVIADO' if evento(extraction, 'CORRIGIDO_MAKER') else 'ENVIADO_MAKER', id_usuario=contexto.id_usuario)
                encaminhar_revisao(self.session, extraction, contexto)
            else:
                ValidacaoDocumentalService(self.session).revalidar(extraction, contexto)
                if prefix_id is not None and extraction.resultado_validacao_documental == 'DIVERGENCIA_PREFIXO':
                    raise ContextoOperacionalError(extraction.motivo_validacao_documental)
                registrar(extraction, 'RASCUNHO_SALVO', id_usuario=contexto.id_usuario)
            if enviar:
                ContaConsumoService(self.session).criar_da_leitura(extraction)
            if commit:
                self.session.commit()
            else:
                self.session.flush()
            return self.resposta(document, extraction)
        except Exception:
            self.session.rollback()
            raise

    def enviar(self, document_id, contexto, valores, prefix_id):
        try:
            document, extraction, prefix = self.obter(document_id, contexto)
            if document.id_usuario_contexto != contexto.id_usuario:
                raise ContextoOperacionalError('Somente o Maker responsável pode encaminhar')
            if extraction and extraction.situacao_validacao == 'processamento_concluido':
                if not valores and (prefix_id is None or prefix and prefix.id_prefixo == prefix_id):
                    return self.resposta(document, extraction)
                raise ContextoOperacionalError('Fatura já encaminhada')
            self.confirmar(document_id, contexto, valores, True, prefix_id=prefix_id, commit=False)
            self.calcular(document_id, contexto, commit=False)
            registrar(extraction, 'NOVA_FATURA', id_usuario=contexto.id_usuario)
            resposta = self.resposta(document, extraction)
            self.session.commit()
            return resposta
        except Exception:
            self.session.rollback()
            raise

    def cancelar(self, document_id, contexto):
        document, extraction, _ = self.obter(document_id, contexto)
        if (document.id_usuario_contexto != contexto.id_usuario or extraction is None
                or extraction.situacao_validacao == 'confirmada_checker'
                or document.conta and any(c.ordens for c in document.conta.calculos)):
            raise ContextoOperacionalError('Fatura indisponível para cancelamento')
        if extraction.situacao_validacao != 'cancelada':
            registrar(extraction, 'CANCELADO_MAKER', id_usuario=contexto.id_usuario)
            extraction.situacao_validacao = 'cancelada'
            if document.conta:
                document.conta.situacao = 'cancelada'
            self.session.commit()

    def nova(self, document_id, contexto):
        document, extraction, _ = self.obter(document_id, contexto)
        if document.id_usuario_contexto != contexto.id_usuario:
            raise ContextoOperacionalError('Jornada pertence a outro usuário')
        if extraction:
            registrar(extraction, 'NOVA_FATURA', id_usuario=contexto.id_usuario)
        else:
            # Upload sem leitura continua no histórico, mas deixa de ser contexto visual.
            document.origem = 'upload_encerrado'
        self.session.commit()

    def fila(self, contexto):
        prefixos = {p.id_prefixo: p for p in ContextoOperacionalService(self.session).prefixos(contexto)}
        extractions = self.session.scalars(select(ExtracaoInteligente).where(
            ExtracaoInteligente.id_prefixo_contexto.in_(prefixos),
            ExtracaoInteligente.documento.has(escopo_documentos(prefixos, contexto.id_usuario)),
            ExtracaoInteligente.situacao_validacao.in_(['processamento_concluido']))).all()
        rows = [self.resposta(e.documento, e) for e in extractions if evento(e, 'CALCULO_DEMO') and evento(e, 'ENVIADO_PARA_VALIDACAO')
                and self.pode_decidir(e.documento, contexto)]
        return sorted(rows, key=lambda r: r['calculo']['data_calculo'], reverse=True)

    def historico(self, contexto):
        """Uma linha por decisão do Checker, a partir do retrato gravado em DECISAO_CHECKER.
        Reenvios do mesmo documento recebem sufixo de rodada: 12, 12-B, 12-C..."""
        prefixos = {p.id_prefixo: p for p in ContextoOperacionalService(self.session).prefixos(contexto)}
        extractions = self.session.scalars(select(ExtracaoInteligente).where(
            ExtracaoInteligente.id_prefixo_contexto.in_(prefixos),
            ExtracaoInteligente.documento.has(escopo_documentos(prefixos, contexto.id_usuario)))).all()
        por_documento = {}
        for e in extractions:
            for d in e.historico_validacao_documental or []:
                if d.get('evento') == 'DECISAO_CHECKER':
                    por_documento.setdefault(e.id_documento, []).append((e, d))
        rows = []
        for id_documento, decisoes in por_documento.items():
            decisoes.sort(key=lambda item: item[1].get('data') or '')
            for rodada, (e, d) in enumerate(decisoes):
                campos = {c.get('campo'): c.get('valor') for c in d.get('campos') or []}
                calculo = d.get('calculo') or {}
                maker = self.session.get(Usuario, e.documento.id_usuario_contexto) if e.documento.id_usuario_contexto else None
                rows.append(dict(
                    id_documento=id_documento, rodada=rodada + 1, formato=e.documento.formato,
                    fatura=str(id_documento) + ('' if rodada == 0 else '-' + (chr(ord('A') + rodada) if rodada < 26 else str(rodada + 1))),
                    tipo='energia' if 'ENERGIA' in str(campos.get('tipo_documento') or '').upper() else 'agua',
                    competencia=campos.get('competencia') or '', prefixo=prefixos[e.id_prefixo_contexto].codigo_prefixo,
                    valor=calculo.get('valor_inicial'), valor_calculado=calculo.get('valor_calculado'),
                    decisao=d.get('decisao'), motivo=d.get('motivo') or '', observacao=d.get('observacao') or '',
                    checker=d.get('usuario_nome') or '', modo_apresentacao=d.get('modo_apresentacao', False), maker=maker.nome if maker else '', data_decisao=d.get('data'),
                    campos=d.get('campos') or [], itens=d.get('itens') or []))
        return sorted(rows, key=lambda r: r['data_decisao'] or '', reverse=True)

    def decidir(self, document_id, contexto, decisao, observacao, motivo="", *, commit=True):
        try:
            document, extraction, _ = self.obter(document_id, contexto)
            if not extraction or extraction.situacao_validacao != 'processamento_concluido':
                raise ContextoOperacionalError('Fatura não está disponível para decisão')
            calculation = evento(extraction, 'CALCULO_DEMO')
            if not calculation:
                raise ContextoOperacionalError('Fatura sem cálculo válido')
            apresentacao = self.apresentacao(document, contexto)
            if not apresentacao and impedido_de_decidir(document, contexto.id_usuario):
                raise SelfApprovalNotAllowedError('Quem preparou ou encaminhou a fatura não pode decidir sobre ela')
            if decisao == 'aprovado':
                ValidacaoDocumentalService(self.session).revalidar(extraction)
                if politica_revisao(extraction)['bloqueia_calculo']:
                    raise ContextoOperacionalError('Documento possui erro bloqueante')
                user = self.session.get(Usuario, contexto.id_usuario)
                limit = self.session.get(Alcada, user.id_alcada) if user.id_alcada else None
                hoje = date.today()
                if not apresentacao and (limit is None or not limit.data_inicio_vigencia <= hoje
                        or limit.data_fim_vigencia is not None and limit.data_fim_vigencia < hoje
                        or limit.limite_financeiro < Decimal(calculation['calculo']['valor_calculado'])):
                    raise InsufficientApprovalLimitError('Alçada financeira inferior ao valor da fatura')
            if decisao == 'rejeitado' and (not motivo.strip() or motivo == 'Outro' and not observacao.strip()):
                raise ContextoOperacionalError('Informe o motivo da devolução e observação para Outro')
            registrar(extraction, 'DECISAO_CHECKER', id_usuario=contexto.id_usuario, papel='checker', modo_apresentacao=apresentacao, decisao=decisao, motivo=motivo, observacao=observacao, estado=extraction.situacao_validacao, versao=extraction.id_extracao, calculo=calculation['calculo'], campos=[dict(campo=f.campo_identificado, valor=f.valor_validado) for f in extraction.dados_extraidos], itens=[dict(id=i.id_item_extraido, tipo=i.tipo_normalizado, valor=str(i.valor_validado)) for i in extraction.itens_extraidos])
            extraction.situacao_validacao = 'confirmada_checker' if decisao == 'aprovado' else 'rejeitada_checker'
            if document.conta:
                document.conta.situacao = extraction.situacao_validacao
            if commit:
                self.session.commit()
            else:
                self.session.flush()
            return self.resposta(document, extraction)
        except Exception:
            self.session.rollback()
            raise
