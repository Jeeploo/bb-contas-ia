"""Decisão determinística. Valores do cadastro nunca substituem evidências ausentes."""
from datetime import datetime, timezone
import unicodedata
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from sqlalchemy import select
from app.core.config import settings
from app.models import ExtracaoInteligente, Concessionaria, UnidadeConsumidora
from app.schemas.leitura_documental import ResultadoDocumental as R, LeituraDocumental
from app.services.contexto_operacional import ContextoOperacionalService
from app.services.exceptions import ContextoOperacionalError, EntityNotFoundError


def normalizar(value):
    return " ".join("".join(c for c in unicodedata.normalize("NFD", str(value or ""))
                            if not unicodedata.combining(c)).upper().split())


UFS = frozenset("AC AL AP AM BA CE DF ES GO MA MT MS MG PA PB PR PE PI RJ RN RS RO RR SC SP SE TO".split())

TIPOS = {"ENERGIA": "energia", "CONTA_ENERGIA": "energia", "AGUA": "agua", "CONTA_AGUA": "agua", "AGUA_SANEAMENTO": "agua"}


class ValidacaoDocumentalService:
    def __init__(self, session):
        self.session = session

    def avaliar(self, dados, id_usuario=None, id_prefixo=None, id_prefixo_conta=None, resolucao_manual=None):
        ufs_permitidas = {item.strip() for item in self.session.info.get("ufs_documentais", settings.uf_mvp.split(","))}
        e = dict(dados_identificados=dict(dados), id_usuario=id_usuario,
                 id_prefixo_solicitado=id_prefixo, uf_mvp=",".join(sorted(ufs_permitidas)),
                 versao_validador=3)
        def result(status, reason, tipo=None):
            pendencias = list(alertas)
            if status != R.VALIDO:
                pendencias.append(dict(tipo=tipo or status.value, mensagem=reason,
                    bloqueia_envio_validacao=True,
                    bloqueia_calculo=True))
            # Verificar todos os mínimos, mesmo quando a decisão cadastral retorna antes.
            for campo in ("tipo_documento", "uf", "municipio", "concessionaria", "unidade_consumidora",
                          "competencia", "data_vencimento", "valor_original"):
                if not str(dados.get(campo) if dados.get(campo) is not None else "").strip():
                    pendencias.append(dict(tipo="CAMPO_OBRIGATORIO", campo=campo,
                        mensagem=f"Campo documental obrigatório ausente: {campo}",
                        bloqueia_envio_validacao=True, bloqueia_calculo=True))
            for campo in ("competencia", "data_vencimento", "valor_original"):
                value = dados.get(campo)
                if value is None or str(value).strip() == "":
                    continue
                try:
                    if campo == "competencia":
                        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", str(value)):
                            raise ValueError()
                    elif campo == "data_vencimento":
                        date.fromisoformat(str(value))
                    else:
                        amount = Decimal(str(value))
                        if not amount.is_finite() or amount < 0:
                            raise ValueError()
                except (ValueError, InvalidOperation):
                    pendencias.append(dict(tipo="CAMPO_INVALIDO", campo=campo,
                        mensagem=f"Campo documental inválido: {campo}",
                        bloqueia_envio_validacao=True, bloqueia_calculo=True))
            e["pendencias"] = pendencias
            return status.value, reason, e
        alertas = []
        def alerta(tipo, mensagem):
            alertas.append(dict(tipo=tipo, mensagem=mensagem, bloqueia_envio_validacao=False, bloqueia_calculo=False))

        tipo = normalizar(dados.get("tipo_documento"))
        if not tipo or tipo in {"DESCONHECIDO", "INDETERMINADO", "FATURA", "CONTA_CONSUMO"}:
            return result(R.EVIDENCIA_INSUFICIENTE, "Tipo documental não confirmado")
        service = TIPOS.get(tipo)
        if service is None:
            return result(R.DOCUMENTO_NAO_SUPORTADO, "Documento não identificado como conta de energia ou água")
        uf = normalizar(dados.get("uf"))
        if uf not in UFS:
            return result(R.EVIDENCIA_INSUFICIENTE, "UF ausente ou inválida")
        if uf not in ufs_permitidas:
            return result(R.REGIAO_NAO_SUPORTADA, "UF identificada fora do escopo do MVP")
        if id_usuario is None:
            return result(R.EVIDENCIA_INSUFICIENTE, "Contexto de usuário ausente")
        if id_prefixo is None:
            from app.services.correspondencia_concessionaria import correspondencias
            matches, _ = correspondencias(self.session, dados.get("concessionaria"))
            unidade = str(dados.get("unidade_consumidora") or "").strip()
            if len(matches) > 1:
                e["identificacao_prefixo"] = "ambigua"
                return result(R.EVIDENCIA_INSUFICIENTE, "Concessionária ambígua. Confirme o prefixo no resumo.")
            if len(matches) == 1 and unidade:
                unit = self.session.scalar(select(UnidadeConsumidora).where(
                    UnidadeConsumidora.id_concessionaria == matches[0].id_concessionaria,
                    UnidadeConsumidora.unidade_consumidora == unidade,
                    UnidadeConsumidora.ativo.is_(True)))
                if unit:
                    status, _, checked = self.avaliar(dados, id_usuario, unit.id_prefixo)
                    if status == R.VALIDO.value and checked.get("id_unidade_consumidora") == unit.id_unidade_consumidora:
                        e["id_prefixo_sugerido"] = unit.id_prefixo
                        e["identificacao_prefixo"] = "exata"
                        return result(R.EVIDENCIA_INSUFICIENTE, "Confirme o prefixo sugerido antes de enviar.")
                    return result(R.EVIDENCIA_INSUFICIENTE, "Vínculo cadastral incompatível com os dados da fatura ou com seus prefixos autorizados.")
            return result(R.EVIDENCIA_INSUFICIENTE, "Prefixo não identificado. Selecione o prefixo no resumo.")
        try:
            prefix = ContextoOperacionalService(self.session).resolver(id_usuario, id_prefixo)
        except (ContextoOperacionalError, EntityNotFoundError) as exc:
            return result(R.EVIDENCIA_INSUFICIENTE, str(exc))
        e.update(prefixo_contexto=prefix.id_prefixo, codigo_prefixo=prefix.codigo_prefixo,
                 id_localidade=prefix.id_localidade, uf_prefixo=prefix.localidade.estado,
                 municipio_prefixo=prefix.localidade.municipio)
        if id_prefixo_conta is not None and prefix.id_prefixo != id_prefixo_conta:
            return result(R.DIVERGENCIA_PREFIXO, "Contexto diferente do prefixo da conta")
        if normalizar(prefix.localidade.estado) != uf:
            return result(R.DIVERGENCIA_PREFIXO, "UF incompatível com o prefixo")
        municipio = normalizar(dados.get("municipio"))
        if not municipio:
            return result(R.EVIDENCIA_INSUFICIENTE, "Município ausente")
        if municipio != normalizar(prefix.localidade.municipio):
            return result(R.DIVERGENCIA_PREFIXO, "Município incompatível com o prefixo")
        nome = normalizar(dados.get("concessionaria"))
        if not nome:
            return result(R.EVIDENCIA_INSUFICIENTE, "Concessionária ausente")
        from app.services.correspondencia_concessionaria import correspondencias
        matches, origem = correspondencias(self.session, dados.get("concessionaria"))
        if resolucao_manual:
            from app.services.correspondencia_concessionaria import normalizar_nome
            candidate = self.session.get(Concessionaria, resolucao_manual["id_concessionaria"])
            if candidate and candidate.ativo and resolucao_manual["nome_normalizado"] == normalizar_nome(dados.get("concessionaria")):
                matches, origem = [candidate], "manual"
        if len(matches) > 1:
            prefixos_possiveis = set(self.session.scalars(select(UnidadeConsumidora.id_prefixo).where(
                UnidadeConsumidora.id_concessionaria.in_(c.id_concessionaria for c in matches),
                UnidadeConsumidora.unidade_consumidora == str(dados.get("unidade_consumidora") or "").strip(),
                UnidadeConsumidora.ativo.is_(True))))
            if prefixos_possiveis and prefix.id_prefixo not in prefixos_possiveis:
                return result(R.DIVERGENCIA_PREFIXO, "Prefixo incompatível com os vínculos cadastrados para a unidade")
        if len(matches) != 1:
            alerta("CORRESPONDENCIA_CONCESSIONARIA", "Concessionária sem correspondência cadastral.")
            if dados.get("unidade_consumidora"):
                alerta("VINCULO_UNIDADE", "Unidade consumidora sem vínculo cadastral ativo.")
            return result(R.VALIDO, "Documento elegível com pendência cadastral")
        concessionaria = matches[0]
        e["id_concessionaria"] = concessionaria.id_concessionaria
        e["nome_concessionaria"] = concessionaria.razao_social
        e["origem_correspondencia"] = origem
        e["origem_resolucao"] = "manual" if origem == "manual" else "automatica"
        if not normalizar(concessionaria.tipo_servico):
            alerta("CADASTRO_INCOMPLETO", "Cadastro da concessionária sem tipo de serviço.")
        elif normalizar(concessionaria.tipo_servico) != normalizar(service):
            return result(R.EVIDENCIA_INSUFICIENTE, "Tipo documental e serviço cadastrado inconsistentes")
        unidade = str(dados.get("unidade_consumidora") or "").strip()
        if not unidade:
            return result(R.EVIDENCIA_INSUFICIENTE, "Unidade consumidora ausente")
        # Identificador exato, mantendo zeros à esquerda; endereço não prova vínculo.
        unit = self.session.scalar(select(UnidadeConsumidora).where(
            UnidadeConsumidora.id_concessionaria == concessionaria.id_concessionaria,
            UnidadeConsumidora.unidade_consumidora == unidade,
            UnidadeConsumidora.ativo.is_(True)))
        if unit is None:
            alerta("VINCULO_UNIDADE", "Unidade consumidora sem vínculo cadastral ativo.")
            return result(R.VALIDO, "Documento elegível com pendência cadastral")
        e.update(id_unidade_consumidora=unit.id_unidade_consumidora,
                 prefixo_unidade=unit.id_prefixo, compatibilidade_unidade=unit.id_prefixo == prefix.id_prefixo)
        if unit.id_prefixo != prefix.id_prefixo:
            return result(R.DIVERGENCIA_PREFIXO, "Unidade vinculada a outro prefixo")
        return result(R.VALIDO, "Tipo, região, usuário e unidade compatíveis")

    def revalidar(self, extraction, contexto=None):
        if contexto is not None:
            prefix = ContextoOperacionalService(self.session).para_documento(contexto, extraction.documento)
            extraction.id_usuario_contexto = contexto.id_usuario
            extraction.id_prefixo_contexto = prefix.id_prefixo if prefix else None
        dados = {}
        duplicated = False
        for field in extraction.dados_extraidos:
            if field.campo_identificado in dados:
                duplicated = True
            dados[field.campo_identificado] = (field.valor_validado
                if field.situacao_validacao == "validada" and field.valor_validado is not None else (field.valor_normalizado if field.valor_normalizado is not None else field.valor_extraido))
        status, reason, evidence = self.avaliar(dados, extraction.id_usuario_contexto,
            extraction.id_prefixo_contexto, extraction.documento.conta.id_prefixo if extraction.documento.conta else extraction.documento.id_prefixo_contexto,
            next((h for h in reversed(extraction.historico_validacao_documental or []) if h.get("evento") == "CONCESSIONARIA_ASSOCIADA"), None))
        if duplicated:
            evidence["pendencias"].append(dict(tipo="CAMPOS_DUPLICADOS", mensagem="Campos duplicados na extração", bloqueia_envio_validacao=True, bloqueia_calculo=True))
            status, reason = R.EVIDENCIA_INSUFICIENTE.value, "Campos duplicados na extração"
        evidence["origens"] = {f.campo_identificado: {"id_dado_extraido": f.id_dado_extraido,
            "valor_extraido": f.valor_extraido, "valor_normalizado": f.valor_normalizado, "valor_validado": f.valor_validado,
            "situacao_validacao": f.situacao_validacao} for f in extraction.dados_extraidos}
        extraction.resultado_validacao_documental = status
        extraction.motivo_validacao_documental = reason
        extraction.evidencias_validacao_documental = evidence
        extraction.historico_validacao_documental = [*(extraction.historico_validacao_documental or []),
            dict(data=datetime.now(timezone.utc).isoformat(), resultado=status, motivo=reason, evidencias=evidence)]
        self.session.flush()
        return extraction


def revalidar_contextos(session):
    for extraction in session.scalars(select(ExtracaoInteligente).where(
            ExtracaoInteligente.id_usuario_contexto.is_not(None)).with_for_update()).all():
        session.expire(extraction, ["dados_extraidos", "documento"])
        ValidacaoDocumentalService(session).revalidar(extraction)


def politica_revisao(extraction):
    """Falha fechada para extrações antigas, até revalidação determinística."""
    pendencias = (extraction.evidencias_validacao_documental or {}).get("pendencias")
    permite = extraction.resultado_validacao_documental == "VALIDO" and pendencias is not None and not any(p.get("bloqueia_envio_validacao", True) for p in pendencias)
    return dict(pendencias=pendencias or [], permite_envio_validacao=permite,
                bloqueia_calculo=extraction.resultado_validacao_documental != "VALIDO" or pendencias is None or any(p.get("bloqueia_calculo", True) for p in pendencias))


def encaminhar_revisao(session, extraction, contexto=None):
    from app.services.exceptions import ContextoOperacionalError
    from app.services.jornada_demo import evento
    if extraction.situacao_validacao == 'cancelada' or evento(extraction, 'CALCULO_DEMO'):
        raise ContextoOperacionalError("Processamento já concluído")
    service = ValidacaoDocumentalService(session)
    service.revalidar(extraction, contexto)
    if not politica_revisao(extraction)["permite_envio_validacao"]:
        raise ContextoOperacionalError("Documento possui pendências que impedem o envio para validação")
    if any(f.situacao_validacao != "validada" for f in extraction.dados_extraidos):
        raise ContextoOperacionalError("Confirme os dados documentais antes de enviar")
    extraction.situacao_validacao = ("revisao_cadastral_pendente"
        if extraction.resultado_validacao_documental != "VALIDO" else "validada")
    extraction.historico_validacao_documental = [*extraction.historico_validacao_documental,
        dict(evento="ENVIADO_PARA_VALIDACAO", papel="maker", id_usuario=contexto.id_usuario if contexto else extraction.id_usuario_contexto, data=datetime.now(timezone.utc).isoformat(),
             situacao=extraction.situacao_validacao)]
    session.flush()
    return extraction
