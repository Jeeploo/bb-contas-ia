"""Fronteira HTTP real: sem override de identidade, sem IA externa."""
import contextlib
from datetime import timedelta
import io
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient
from app.main import app
from app.core.config import settings
from app.api.auth_dependencies import authorize_request, get_current_user
from app.api.dependencies import get_contexto_operacional
from app import models
from app.models import Usuario, Prefixo, UsuarioPrefixo
from app.models.auth_demo import CredencialDemo, SessaoDemo
from app.services.auth_demo import COOKIE, now, token_hash, verify_secret, hash_secret
from app.services.contexto_operacional import ContextoOperacionalService
from app.schemas.vinculos import UsuarioPrefixoEntrada
from scripts.seed_demo import prepare
from scripts.prepare_demo_auth import provision, PROFILES, demo_access
from tests.test_api import ApiTestCase
from tests.test_document_ai import raw, image_bytes
from app.document_ai.base import InterpretacaoAI
from app.document_ai.normalizacao import normalizar_leitura


class DemoAuthTests(ApiTestCase):
    def setUp(self):
        super().setUp()
        from app.services.login_rate_limit import LoginRateLimiter
        limiter = patch.object(app.state, 'login_limiter', LoginRateLimiter())
        limiter.start()
        self.addCleanup(limiter.stop)
        with contextlib.redirect_stdout(io.StringIO()):
            self.manifest=prepare(self.client,'auth')
        config=patch.object(settings,'demo_auth_enabled',True);config.start();self.addCleanup(config.stop)
        self.access={m: {key: value for key, value in values.items() if key != 'perfil'} for m, values in demo_access().items()}
        with Session(self.engine) as session:
            # Fixture reproduz os vínculos já preparados do ambiente de apresentação.
            for matricula, _, codes in PROFILES:
                user = session.query(Usuario).filter_by(matricula=matricula).one()
                entries = [UsuarioPrefixoEntrada(id_prefixo=session.query(Prefixo).filter_by(codigo_prefixo=code).one().id_prefixo, ativo=True, principal=i == 0) for i, code in enumerate(codes)]
                ContextoOperacionalService(session).definir(user.id_usuario, entries)
            provision(session,self.access)
        p=self.manifest['prefixos']['REC-DEMO']['id_prefixo']
        c=self.client.post('/api/v1/contas_consumo',json=dict(numero_conta='AUTH',competencia='2026-09',data_vencimento='2026-10-20',valor_original='736.53',categoria='energia',situacao='pendente',id_prefixo=p,id_concessionaria=self.manifest['concessionarias']['energia']['id_concessionaria'])).json()
        calc=self.client.post('/api/v1/calculos',json=dict(data_calculo='2026-10-06T12:00:00',valor_inicial='736.53',valor_calculado='736.53',situacao='validado',id_conta=c['id_conta'],id_regra=1)).json()
        self.order=self.client.post('/api/v1/ordens_pagamento',json=dict(data_criacao='2026-10-06T12:00:00',data_prevista_pagamento='2026-10-20',valor_total='736.53',situacao='pendente',id_calculo=calc['id_calculo'],id_sistema=1,id_usuario_criador=self.manifest['usuarios']['maker']['id_usuario'])).json()
        for dependency in (authorize_request,get_current_user,get_contexto_operacional):
            app.dependency_overrides.pop(dependency,None)

    def login(self, matricula='DEMO-maker', **changes):
        return self.client.post('/api/v1/auth/login',json=dict(matricula=matricula,senha=changes.get('senha',self.access[matricula]['senha']),segundo_fator=changes.get('segundo_fator',self.access[matricula]['segundo_fator'])))

    def decision(self, **changes):
        return self.client.post('/api/v1/aprovacoes',json=dict(id_ordem=self.order['id_ordem'],decisao='aprovado',data_hora='2026-11-01T12:00:00',**changes))

    def test_faturas_preservam_vencimento_e_distinguem_estados_definitivos(self):
        self.assertEqual(self.login('DEMO-checker').status_code, 200)
        with Session(self.engine) as session:
            conta = session.get(models.Calculo, self.order['id_calculo']).conta
            id_fatura = f'conta-{conta.id_conta}'
            id_conta = conta.id_conta

        def conferir(status):
            response = self.client.get('/api/v1/faturas')
            self.assertEqual(response.status_code, 200)
            fatura = next(f for f in response.json() if f['id_fatura'] == id_fatura)
            self.assertEqual(fatura['status_operacional'], status)
            self.assertEqual(fatura['data_vencimento'], '2026-10-20')

        conferir('pendente')
        with Session(self.engine) as session:
            session.get(models.ContaConsumo, id_conta).situacao = 'cancelada'
            session.commit()
        conferir('cancelada')

        with Session(self.engine) as session:
            session.get(models.ContaConsumo, id_conta).situacao = 'pendente'
            session.commit()
        response = self.client.post('/api/v1/aprovacoes', json={
            'id_ordem': self.order['id_ordem'], 'decisao': 'rejeitado',
            'data_hora': '2026-11-01T12:00:00',
        })
        self.assertEqual(response.status_code, 201, response.text)
        conferir('rejeitada')

    def test_cinco_perfis_com_credenciais_simples(self):
        for i, (matricula, _, _) in enumerate(PROFILES, 1):
            with self.subTest(matricula=matricula):
                response = self.login(matricula, senha=str(i), segundo_fator=str(i))
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()['usuario']['matricula'], matricula)

    def test_config_e_preparacao_desabilitadas(self):
        self.assertTrue(self.client.get('/api/v1/auth/config').json()['demo_mode'])
        with patch.object(settings, 'demo_auth_enabled', False), Session(self.engine) as session:
            self.assertFalse(self.client.get('/api/v1/auth/config').json()['demo_mode'])
            with self.assertRaises(RuntimeError):
                provision(session)

    def test_demonstrador_recusado_em_banco_diferente_e_na_producao(self):
        from app.services.auth_demo import PRESENTER
        credential = self.access['DEMO-maker']
        with Session(self.engine) as session:
            user = Usuario(matricula=PRESENTER, nome='Demonstrador BB Contas IA',
                           cargo='Demonstrador', funcao='demonstrador', situacao='ativo')
            session.add(user)
            session.flush()
            session.add(CredencialDemo(id_usuario=user.id_usuario,
                                       senha_hash=hash_secret(credential['senha']),
                                       fator_hash=hash_secret(credential['segundo_fator'])))
            token = 'sessao-demonstrador-previamente-ativa'
            session.add(SessaoDemo(token_hash=token_hash(token), id_usuario=user.id_usuario,
                                  expira_em=now() + timedelta(minutes=5)))
            session.commit()
        self.access[PRESENTER] = credential
        for env, url, enabled in (
            ('test', 'postgresql+psycopg:///outra_base', True),
            ('test', 'postgresql+psycopg:///bb_contas_ia_demo', True),
            ('production', 'postgresql+psycopg:///bb_contas_ia_demo', True),
            ('test', 'postgresql+psycopg:///bb_contas_ia_demo', False),
        ):
            with self.subTest(env=env, url=url, enabled=enabled), patch.multiple(
                    settings, demo_mode=True, demo_presentation_enabled=enabled, database_url=url, app_env=env):
                self.assertEqual(self.login(PRESENTER).status_code, 401)
                profiles = self.client.get('/api/v1/auth/config').json()['perfis']
                self.assertNotIn(PRESENTER, {p['matricula'] for p in profiles})
                self.client.cookies.set(COOKIE, token)
                self.assertEqual(self.client.get('/api/v1/auth/sessao').status_code, 401)
                self.client.cookies.clear()

    def test_login_cookie_persistencia_logout_e_revogacao(self):
        self.assertEqual(self.client.get('/api/v1/contas_consumo').status_code,401)
        response=self.login();self.assertEqual(response.status_code,200,response.text)
        self.assertIn('HttpOnly',response.headers['set-cookie']);self.assertIn('SameSite=strict',response.headers['set-cookie'])
        self.assertNotIn('senha',response.text);self.assertNotIn('token',response.text)
        token=self.client.cookies.get(COOKIE)
        with TestClient(app) as browser:
            browser.cookies.set(COOKIE,token,path='/api/v1')
            self.assertEqual(browser.get('/api/v1/auth/sessao').json(),response.json())
        with Session(self.engine) as session:
            self.assertIsNotNone(session.get(SessaoDemo,token_hash(token)));self.assertIsNone(session.get(SessaoDemo,token))
            credential=session.get(CredencialDemo,response.json()['usuario']['id_usuario'])
            self.assertNotEqual(credential.senha_hash,self.access['DEMO-maker']['senha'])
            self.assertTrue(verify_secret(self.access['DEMO-maker']['senha'],credential.senha_hash))
        self.assertEqual(self.client.post('/api/v1/auth/logout').status_code,204)
        self.client.cookies.set(COOKIE,token,path='/api/v1')
        self.assertEqual(self.client.get('/api/v1/auth/sessao').status_code,401)

    def test_login_invalido_e_erros_sem_segredos(self):
        for changes in (dict(senha='errada'),dict(segundo_fator='errado')):
            self.assertEqual(self.login(**changes).status_code,401)
        self.assertEqual(self.client.post('/api/v1/auth/login',json=dict(matricula='ausente',senha='segredo',segundo_fator='segredo')).status_code,401)
        response=self.client.post('/api/v1/auth/login',json=dict(matricula='DEMO-maker',senha='s'*300,segundo_fator='codigo-secreto'))
        self.assertEqual(response.status_code,422);self.assertNotIn('codigo-secreto',response.text);self.assertNotIn('s'*100,response.text);self.assertNotIn('"input"',response.text)

    def test_expiracao_usuario_inativo_e_feature_desabilitada(self):
        self.login();token=self.client.cookies.get(COOKIE)
        with Session(self.engine) as s:
            s.get(SessaoDemo,token_hash(token)).expira_em=now()-timedelta(seconds=1);s.commit()
        self.assertEqual(self.client.get('/api/v1/auth/sessao').status_code,401)
        self.login()
        with Session(self.engine) as s:
            s.get(Usuario,self.manifest['usuarios']['maker']['id_usuario']).situacao='inativo';s.commit()
        self.assertEqual(self.client.get('/api/v1/auth/sessao').status_code,401)
        with patch.object(settings,'demo_auth_enabled',False):self.assertEqual(self.login().status_code,503)

    def test_prefixo_unico_exposto_como_vinculo(self):
        data=self.login().json()
        self.assertEqual([p['codigo_prefixo'] for p in data['prefixos']],['REC-DEMO'])
        self.assertNotIn('id_prefixo_ativo', data)
        self.assertEqual([p['codigo_prefixo'] for p in self.client.get('/api/v1/prefixos').json()],['REC-DEMO'])
        self.assertEqual(len(self.client.get('/api/v1/usuarios').json()),1)

    def test_sessao_com_varios_vinculos_sem_prefixo_ativo(self):
        data = self.login('DEMO-maker-multi').json()
        self.assertEqual({p['codigo_prefixo'] for p in data['prefixos']}, {'REC-DEMO', 'PAU-DEMO'})
        self.assertNotIn('id_prefixo_ativo', data)
        self.assertEqual(self.client.patch('/api/v1/auth/prefixo', json={'id_prefixo': 1}).status_code, 404)
        self.assertEqual(self.client.get('/api/v1/documentos/jornada/atual').status_code, 200)

    def test_identidade_forjada_e_edicao_de_privilegios_recusadas(self):
        self.login();other=self.manifest['usuarios']['checker']['id_usuario']
        self.assertEqual(self.decision(id_usuario=other).status_code,403)
        self.assertEqual(self.client.post('/api/v1/documentos/upload',params=dict(id_usuario=other),files={'file':('c.png',image_bytes(),'image/png')}).status_code,403)
        self.assertEqual(self.client.put(f'/api/v1/usuarios/{other}/prefixos',json={'vinculos':[]}).status_code,403)
        self.assertEqual(self.client.patch('/api/v1/usuarios/1',json=dict(id_alcada=999)).status_code,403)
        self.assertEqual(self.client.patch(f"/api/v1/ordens_pagamento/{self.order['id_ordem']}",json=dict(situacao='aprovada')).status_code,403)

    def test_maker_checker_e_alcada(self):
        self.login();self.assertEqual(self.decision().status_code,409)
        self.login('DEMO-maker-multi');self.assertEqual(self.decision().status_code,403)
        self.login('DEMO-limite-baixo');r=self.decision();self.assertEqual(r.status_code,403,r.text);self.assertIn('Alçada',r.text)
        self.login('DEMO-checker');r=self.decision();self.assertEqual(r.status_code,201,r.text)
        self.assertEqual(r.json()['id_usuario'],self.manifest['usuarios']['checker']['id_usuario'])

    def test_rotas_novas_exigem_sessao_e_checker_respeita_prefixo(self):
        for path in ('faturas', 'relatorios/financeiros', 'relatorios/consumo/filtros',
                     'notificacoes', 'documentos/jornada/checker/historico'):
            self.assertEqual(self.client.get(f'/api/v1/{path}').status_code, 401)
        self.login()
        self.assertEqual(self.client.get('/api/v1/documentos/jornada/checker').status_code, 403)
        self.assertEqual(self.client.get('/api/v1/documentos/jornada/checker/historico').status_code, 403)
        self.assertEqual(self.client.post('/api/v1/documentos/1/decisao-checker',
                                         json={'decisao': 'rejeitado', 'motivo': 'Teste'}).status_code, 403)
        self.assertEqual(self.client.patch('/api/v1/notificacoes/1-0/lida').status_code, 404)
        self.assertEqual(self.client.post('/api/v1/notificacoes/marcar-lidas').status_code, 204)
        options = self.client.get('/api/v1/relatorios/financeiros/filtros').json()
        self.assertTrue({'REC-DEMO', 'PAU-DEMO'} <= {a['id'] for a in options['agencias']})
        self.assertEqual(self.client.get('/api/v1/relatorios/consumo', params={'id_prefixo': 999}).status_code, 200)
        self.login('DEMO-checker')
        self.assertEqual(self.client.get('/api/v1/documentos/jornada/checker/historico').status_code, 200)
        self.assertEqual(self.client.post('/api/v1/documentos/upload',
                                          files={'file': ('c.png', image_bytes(), 'image/png')}).status_code, 403)

    def test_upload_sem_prefixo_com_reenvio_e_checker_duplo(self):
        gerencia = self.manifest['usuarios']['checker']['id_usuario']
        with Session(self.engine) as session:
            session.get(Usuario, gerencia).funcao = 'maker checker'
            session.commit()
        auth = self.login('DEMO-checker').json()
        self.assertEqual(set(auth['usuario']['permissoes']), {'maker', 'checker'})
        self.assertEqual(self.client.get('/api/v1/documentos/jornada/checker').status_code, 200)
        rec = self.manifest['prefixos']['REC-DEMO']['id_prefixo']
        pau = self.manifest['prefixos']['PAU-DEMO']['id_prefixo']
        # O Maker de Recife, que também passa a ser Checker, terá alçada vigente.
        maker = self.manifest['usuarios']['maker']['id_usuario']
        with Session(self.engine) as session:
            outro = session.get(Usuario, maker)
            outro.funcao = 'maker checker'
            outro.id_alcada = session.get(Usuario, gerencia).id_alcada
            session.commit()
        self.login()
        with TemporaryDirectory() as directory, patch.object(settings, 'document_storage_path', directory), patch.object(settings, 'demo_mode', True):
            response = self.client.post('/api/v1/documentos/upload', files={'file': ('conta.png', image_bytes(), 'image/png')})
            self.assertEqual(response.status_code, 201, response.text)
            doc = response.json()
            self.assertIsNone(doc['id_prefixo_contexto'])
            base = f"/api/v1/documentos/{doc['id_documento']}"
            leitura = dict(tipo_documento='ENERGIA', uf='PE', municipio='Recife',
                           concessionaria=self.manifest['concessionarias']['energia']['razao_social'],
                           unidade_consumidora='UC-REC-ENERGIA-DEMO-001', competencia='2026-09',
                           data_vencimento='2026-10-21', valor_total='92.66', consumo='31')
            result = self.client.post(base + '/interpretacao', json={'leitura': leitura})
            self.assertEqual(result.status_code, 201, result.text)
            self.assertEqual(result.json()['evidencias_validacao_documental']['id_prefixo_sugerido'], rec)
            self.assertEqual(self.client.post(base + '/confirmar-jornada', json={'id_prefixo': pau}).status_code, 403)
            self.assertEqual(self.client.post(base + '/confirmar-jornada', json={}).status_code, 403)
            self.assertEqual(self.client.get(base + '/arquivo').content, image_bytes())
            self.assertEqual(self.client.get('/api/v1/documentos/jornada/atual').json()['documento']['id_documento'], doc['id_documento'])
            response = self.client.post(base + '/confirmar-jornada', json={'id_prefixo': rec})
            self.assertEqual(response.status_code, 200, response.text)
            response = self.client.post(base + '/calcular-demo')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.client.post(base + '/decisao-checker', json={'decisao': 'aprovado'}).status_code, 409)
            self.login('DEMO-maker-paulista')
            self.assertEqual(self.client.get(base + '/arquivo').status_code, 404)
            self.login('DEMO-limite-baixo')
            response = self.client.post(base + '/decisao-checker', json={'decisao': 'aprovado'})
            self.assertEqual(response.status_code, 403, response.text)
            self.assertIn('Alçada', response.text)
            self.login('DEMO-checker')
            response = self.client.post(base + '/decisao-checker', json={'decisao': 'rejeitado', 'motivo': 'Revisar valor'})
            self.assertEqual(response.status_code, 200, response.text)
            self.login()
            response = self.client.post(base + '/confirmar-jornada', json={'id_prefixo': rec})
            self.assertEqual(response.status_code, 200, response.text)
            response = self.client.post(base + '/calcular-demo')
            self.assertEqual(response.status_code, 200, response.text)
            self.login()
            self.assertEqual(self.client.post(base + '/decisao-checker', json={'decisao': 'aprovado'}).status_code, 409)
            # Um responsável registrado somente na rodada anterior também fica impedido.
            with Session(self.engine) as session:
                anterior = session.query(Usuario).filter_by(matricula='DEMO-maker-multi').one()
                anterior.funcao = 'maker checker'
                anterior.id_alcada = session.get(Usuario, gerencia).id_alcada
                extraction = session.get(models.Documento, doc['id_documento']).extracoes[0]
                history = extraction.historico_validacao_documental
                primeira_rodada = next(i for i, event in enumerate(history) if event.get('evento') == 'ENVIADO_MAKER')
                extraction.historico_validacao_documental = [
                    *history[:primeira_rodada],
                    {**history[primeira_rodada], 'id_usuario': anterior.id_usuario},
                    *history[primeira_rodada + 1:],
                ]
                session.commit()
            self.login('DEMO-maker-multi')
            self.assertEqual(self.client.post(base + '/decisao-checker', json={'decisao': 'aprovado'}).status_code, 409)
            self.login('DEMO-checker')
            response = self.client.post(base + '/decisao-checker', json={'decisao': 'aprovado'})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(self.client.get('/api/v1/relatorios/resumo').json()['quantidade'], 1)

    def test_relatorios_globais_sem_limite_e_csv_filtrado(self):
        from datetime import datetime
        from decimal import Decimal
        from app.services.jornada_demo import registrar
        prefixos = [self.manifest['prefixos'][codigo]['id_prefixo'] for codigo in ('REC-DEMO', 'PAU-DEMO')]
        with Session(self.engine) as session:
            concessionaria = self.manifest['concessionarias']['energia']['id_concessionaria']
            for index in range(105):
                prefixo = prefixos[index % 2]
                doc = models.Documento(tipo_documento='fatura', formato='pdf', data_recebimento=datetime(2026, 9, 1),
                    caminho_arquivo=f'existente/{index}.pdf', origem='snapshot', id_prefixo_contexto=prefixo)
                ext = models.ExtracaoInteligente(documento=doc, data_processamento=datetime(2026, 9, 1),
                    situacao_validacao='confirmada_checker', id_prefixo_contexto=prefixo)
                registrar(ext, 'DECISAO_CHECKER', decisao='aprovado', calculo={'valor_calculado': '8.50'},
                          campos=[{'campo': key, 'valor': value} for key, value in
                                  dict(tipo_documento='ENERGIA', competencia='2026-09', valor_original='10.00',
                                       consumo='3', concessionaria=session.get(models.Concessionaria, concessionaria).razao_social).items()])
                session.add(doc)
            session.commit()
        for login in ('DEMO-maker', 'DEMO-maker-paulista'):
            self.assertEqual(self.login(login).status_code, 200)
            response = self.client.get('/api/v1/relatorios/financeiros')
            self.assertEqual(response.status_code, 200, response.text)
            kpis = response.json()['kpis']
            self.assertEqual(kpis['faturas']['valor'], 105)
            self.assertEqual(Decimal(kpis['total']['valor']), Decimal('892.50'))
            self.assertEqual(Decimal(kpis['original']['valor']), Decimal('1050.00'))
            consumo = self.client.get('/api/v1/relatorios/consumo').json()
            self.assertEqual(Decimal(consumo['totais']['energia']), 315)
            response = self.client.get('/api/v1/relatorios/exportacao', params={
                'id_prefixo': prefixos[1], 'competencia_fatura': '2026-09', 'situacao': 'validada', 'conta': 'energia'})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(response.text.splitlines()), 53)
            self.assertTrue(all('PAU-DEMO' in row for row in response.text.splitlines()[1:]))
            response = self.client.get('/api/v1/relatorios/exportacao', params={'somente_consumo': True})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(len(response.text.splitlines()), 106)
        with Session(self.engine) as session:
            self.assertEqual(session.query(models.Documento).filter(models.Documento.origem == 'snapshot').count(), 105)
            self.assertEqual(session.query(models.ExtracaoInteligente).filter_by(situacao_validacao='confirmada_checker').count(), 105)

    def test_processamento_recebe_identidade_da_sessao_e_isola_documentos(self):
        self.login();temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        original=raw(concessionaria='ENERGIA DEMO PE',unidade_consumidora='UC-REC-ENERGIA-DEMO-001')
        provider=Mock(provider='gemini',modelo='simulado')
        provider.interpretar_documento.return_value=InterpretacaoAI(normalizar_leitura(original),original,dict(status='concluida'))
        with patch.object(settings,'document_storage_path',temp.name),patch('app.services.leitura_inteligente.get_document_ai_provider',return_value=provider):
            r=self.client.post('/api/v1/documentos/upload',files={'file':('c.png',image_bytes(),'image/png')});self.assertEqual(r.status_code,201,r.text)
            id=r.json()['id_documento'];r=self.client.post(f'/api/v1/documentos/{id}/processar-inteligente');self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(r.json()['extracao']['id_usuario_contexto'],self.manifest['usuarios']['maker']['id_usuario'])
            self.assertIsNone(r.json()['extracao']['id_prefixo_contexto'])
            self.assertEqual(r.json()['extracao']['evidencias_validacao_documental']['id_prefixo_sugerido'],
                             self.manifest['prefixos']['REC-DEMO']['id_prefixo'])
            self.login('DEMO-maker-paulista')
            self.assertEqual(self.client.get(f'/api/v1/documentos/{id}').status_code,404)
            self.assertEqual(self.client.post(f'/api/v1/documentos/{id}/processar-inteligente').status_code,404)
            self.assertNotIn(id,[d['id_documento'] for d in self.client.get('/api/v1/documentos').json()]);provider.interpretar_documento.assert_called_once()

    def test_csrf_origem_externa_recusada(self):
        payload=dict(matricula='DEMO-maker',**self.access['DEMO-maker'])
        self.assertEqual(self.client.post('/api/v1/auth/login',headers={'Origin':'https://externo.invalid'},json=payload).status_code,403)
        self.login();self.assertEqual(self.client.post('/api/v1/auth/logout',headers={'Origin':'https://externo.invalid'}).status_code,403)
        self.assertEqual(self.client.get('/api/v1/auth/sessao').status_code,200)

    def test_preparacao_preserva_usuarios_e_hashes(self):
        with Session(self.engine) as s:
            before=[(c.id_usuario,c.senha_hash,c.fator_hash) for c in s.query(CredencialDemo).all()];count=s.query(Usuario).count()
            provision(s,self.access)
            self.assertEqual([(c.id_usuario,c.senha_hash,c.fator_hash) for c in s.query(CredencialDemo).all()],before);self.assertEqual(s.query(Usuario).count(),count)

    def test_preparacao_migra_credenciais_sem_alterar_vinculos_ou_alcadas(self):
        self.login()
        token = self.client.cookies.get(COOKIE)
        with Session(self.engine) as s:
            users = [(u.id_usuario, u.id_alcada, u.id_prefixo) for u in s.query(Usuario).all()]
            links = [(l.id_usuario, l.id_prefixo, l.ativo, l.principal) for l in s.query(UsuarioPrefixo).all()]
            credential = s.get(CredencialDemo, self.manifest['usuarios']['maker']['id_usuario'])
            credential.senha_hash = hash_secret('senha-anterior')
            credential.fator_hash = hash_secret('codigo-anterior')
            s.commit()
            provision(s)
            self.assertIsNone(s.get(SessaoDemo, token_hash(token)))
            self.assertTrue(verify_secret('1', credential.senha_hash))
            self.assertTrue(verify_secret('1', credential.fator_hash))
            self.assertNotEqual(credential.senha_hash, credential.fator_hash)
            self.assertEqual(users, [(u.id_usuario, u.id_alcada, u.id_prefixo) for u in s.query(Usuario).all()])
            self.assertEqual(links, [(l.id_usuario, l.id_prefixo, l.ativo, l.principal) for l in s.query(UsuarioPrefixo).all()])
        self.assertEqual(self.client.get('/api/v1/auth/sessao').status_code, 401)
        self.assertEqual(self.login().status_code, 200)

    def test_ordem_usa_autor_da_sessao_e_recusa_calculo_externo(self):
        self.login()
        data={k:v for k,v in self.order.items() if k not in {'id_ordem','id_usuario_criador'}}
        response=self.client.post('/api/v1/ordens_pagamento',json=data)
        self.assertEqual(response.status_code,201,response.text)
        self.assertEqual(response.json()['id_usuario_criador'],self.manifest['usuarios']['maker']['id_usuario'])
        data['id_calculo']=self.manifest['ordem']['id_calculo']  # Cadastro legado fora do escopo REC-DEMO.
        import json
        for mime in ('application/json','APPLICATION/JSON','application/vnd.demo+json'):
            with self.subTest(mime=mime):
                response=self.client.post('/api/v1/ordens_pagamento',content=json.dumps(data),headers={'Content-Type':mime})
                self.assertEqual(response.status_code,404,response.text)

    def endpoint(self, id=999):
        return f'/api/v1/extracoes_inteligentes/{id}/resolver-concessionaria'

    def test_exige_sessao(self):
        self.assertEqual(self.client.post(self.endpoint(),json={'id_concessionaria':1}).status_code,401)

    def test_exige_escopo_autorizado(self):
        self.login()
        self.assertEqual(self.client.post(self.endpoint(),json={'id_concessionaria':1}).status_code,404)
        with Session(self.engine) as s:
            for link in s.query(models.UsuarioPrefixo).filter_by(id_usuario=self.manifest['usuarios']['maker']['id_usuario']): link.ativo=False; link.principal=False
            s.commit()
        self.assertEqual(self.client.post(self.endpoint(),json={'id_concessionaria':1}).status_code,404)

    def test_listagem_minima_ativa(self):
        self.login()
        response=self.client.get('/api/v1/concessionarias/elegiveis/associacao')
        self.assertEqual(response.status_code,200,response.text)
        self.assertTrue(response.json())
        self.assertEqual(set(response.json()[0]),{'id_concessionaria','nome','ativo'})

    def test_identidade_frontend_recusada(self):
        self.login()
        self.assertEqual(self.client.post(self.endpoint(self.persisted_extraction()),json={'id_concessionaria':1,'id_usuario':999}).status_code,403)


    def persisted_extraction(self):
        from datetime import datetime
        with Session(self.engine) as s:
            p = self.manifest['prefixos']['REC-DEMO']['id_prefixo']
            doc = models.Documento(tipo_documento='fatura', formato='pdf', data_recebimento=datetime.now(),
                origem='snapshot', caminho_arquivo='001763932016.pdf', id_prefixo_contexto=p)
            s.add(doc); s.flush()
            e = models.ExtracaoInteligente(id_documento=doc.id_documento, data_processamento=datetime.now(),
                situacao_validacao='revisao_cadastral_pendente', id_usuario_contexto=self.manifest['usuarios']['maker']['id_usuario'],
                id_prefixo_contexto=p)
            s.add(e); s.flush()
            values = dict(tipo_documento='ENERGIA', uf='PE', municipio='Recife',
                concessionaria='COMPANHIA ENERGÉTICA DE PERNAMBUCO', unidade_consumidora='001',
                competencia='2026-09', data_vencimento='2026-10-20', valor_original='736.53')
            for name, value in values.items():
                s.add(models.DadoExtraido(id_extracao=e.id_extracao,campo_identificado=name,
                    valor_extraido=value,valor_validado=value,situacao_validacao='validada'))
            s.commit()
            return e.id_extracao

    def test_confirmar_jornada_autenticada_cadastro_opcional_agua_e_energia(self):
        # Regressão: confirmar-jornada era classificada como mutação administrativa.
        for tipo in ('AGUA', 'ENERGIA'):
            for unknown, unlinked in ((True, False), (False, True), (True, True)):
                with self.subTest(tipo=tipo, unknown=unknown, unlinked=unlinked):
                    self.login()
                    extraction_id = self.persisted_extraction()
                    with Session(self.engine) as session:
                        extraction = session.get(models.ExtracaoInteligente, extraction_id)
                        document = extraction.documento
                        document.id_usuario_contexto = self.manifest['usuarios']['maker']['id_usuario']
                        document_id = document.id_documento
                        service = 'agua' if tipo == 'AGUA' else 'energia'
                        utility = self.manifest['concessionarias'][service]
                        unit = session.query(models.UnidadeConsumidora).filter_by(
                            id_prefixo=document.id_prefixo_contexto, id_concessionaria=utility['id_concessionaria']).first()
                        self.assertIsNotNone(unit)
                        changes = dict(tipo_documento=tipo,
                            concessionaria='COMPANHIA PERNAMBUCANA DE SANEAMENTO' if unknown else utility['razao_social'],
                            unidade_consumidora='SEM-VINCULO' if unlinked else unit.unidade_consumidora,
                            competencia='2026-08', data_vencimento='2026-09-15', valor_original='92.66')
                        for field in extraction.dados_extraidos:
                            if field.campo_identificado in changes:
                                field.valor_extraido = field.valor_validado = changes[field.campo_identificado]
                        session.commit()
                    with patch.object(settings, 'demo_mode', True), patch(
                        'app.services.leitura_inteligente.get_document_ai_provider', side_effect=AssertionError('IA proibida')):
                        response = self.client.post(f'/api/v1/documentos/{document_id}/confirmar-jornada', json={'valores': {}, 'enviar': True})
                        self.assertEqual(response.status_code, 200, response.text)
                        e = response.json()['processamento']['extracao']
                        self.assertTrue(e['permite_envio_validacao'])
                        self.assertFalse(e['bloqueia_calculo'])
                        self.assertEqual({p['tipo'] for p in e['pendencias']},
                            ({'CORRESPONDENCIA_CONCESSIONARIA'} if unknown else set()) |
                            ({'VINCULO_UNIDADE'} if unlinked or unknown else set()))
                        response = self.client.post(f'/api/v1/documentos/{document_id}/calcular-demo')
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertEqual(response.json()['valor_inicial'], '92.66')
                        self.assertEqual(self.client.get('/api/v1/documentos/jornada/checker').status_code, 403)
                        self.assertEqual(self.login('DEMO-checker').status_code, 200)
                        fila = self.client.get('/api/v1/documentos/jornada/checker')
                        self.assertEqual(fila.status_code, 200, fila.text)
                        self.assertTrue(any(j['documento']['id_documento'] == document_id for j in fila.json()))
                    self.login('DEMO-maker-paulista')
                    response = self.client.post(f'/api/v1/documentos/{document_id}/confirmar-jornada', json={})
                    self.assertEqual(response.status_code, 404, response.text)

    def test_associacao_http_identidade_sessao_sem_ia(self):
        user = self.login().json()['usuario']['id_usuario']
        eid = self.persisted_extraction()
        cid = self.manifest['concessionarias']['energia']['id_concessionaria']
        with patch('app.services.leitura_inteligente.get_document_ai_provider',side_effect=AssertionError('IA proibida')):
            response = self.client.post(self.endpoint(eid),json={'id_concessionaria':cid})
        self.assertEqual(response.status_code,200,response.text)
        e = response.json()
        self.assertEqual(e['evidencias_validacao_documental']['id_concessionaria'],cid)
        audit = next(h for h in e['historico_validacao_documental'] if h.get('evento')=='CONCESSIONARIA_ASSOCIADA')
        self.assertEqual(audit['id_usuario'],user)
        self.assertEqual(audit['nome_extraido'],'COMPANHIA ENERGÉTICA DE PERNAMBUCO')
        with Session(self.engine) as s:
            self.assertEqual(s.query(models.ConcessionariaAlias).count(),1)

    def test_associacao_http_inexistente_e_identidade_extra(self):
        user = self.login().json()['usuario']['id_usuario']
        eid = self.persisted_extraction()
        response = self.client.post(self.endpoint(eid),json={'id_concessionaria':999999})
        self.assertEqual(response.status_code,403,response.text)
        response = self.client.post(self.endpoint(eid),json={'id_concessionaria':1,'id_usuario':user})
        self.assertEqual(response.status_code,422,response.text)
