"""Contratos do seed sem conexões externas."""
from collections import Counter
from contextlib import redirect_stderr
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from botocore.exceptions import ClientError, EndpointConnectionError
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.api.routes.relatorios import Consulta, consumo, financeiro
from app.models import Base, Documento, ExtracaoInteligente, Prefixo
from app.models.auth_demo import CredencialDemo
from app.services.jornada_demo import evento
from app.processing.storage import LocalDocumentStorage, get_document_storage
from app.services.exceptions import DocumentStorageError
from scripts import seed_publicacao_demo as seed


HOST = 'ep-publicacao.sa-east-1.aws.neon.tech'
DATABASE = 'bb_contas_ia_demo'
REVISION = '3e9d7b41c6a2'


class SeedTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.env_file = self.directory / '.env'
        self.args = SimpleNamespace(arquivo_ambiente=self.env_file,
                                    arquivo_acessos=self.directory / 'demo-acessos.json',
                                    confirmar_remoto=f'{HOST}/{DATABASE}', dry_run=True, tamanho_lote=100)
        self.env = self.enterContext(patch.object(seed, 'AMBIENTE_INICIAL', {
            'BB_SEED_REMOTO_DEDICADO': 'true',
            'DATABASE_URL': 'postgresql://localhost/bb_contas_ia',
        }))
        self.enterContext(patch.dict(seed.os.environ, {}, clear=True))
        self.enterContext(patch('socket.socket.connect', side_effect=AssertionError('Rede proibida')))
        self.write_env()

    def write_env(self, **overrides):
        values = {
            'DATABASE_URL': f'postgresql://demo:fake@{HOST}/{DATABASE}?sslmode=verify-full&channel_binding=require',
            'DEMO_MODE': 'true', 'DOCUMENT_STORAGE_PROVIDER': 'r2', 'R2_BUCKET': 'bb-contas-demo',
            'R2_ENDPOINT': 'https://' + 'a' * 32 + '.r2.cloudflarestorage.com',
            'R2_ACCESS_KEY_ID': 'fake-access', 'R2_SECRET_ACCESS_KEY': 'fake-secret',
        }
        self.env_file.write_text(''.join(f'{k}={v}\n' for k, v in (values | overrides).items()))
        self.env_file.chmod(0o600)

    def test_authorization_uses_private_configuration_for_database_and_r2(self):
        url, config, remote = seed.configurar(self.args)
        self.assertTrue(remote)
        self.assertEqual((url.host, url.database), (HOST, DATABASE))
        self.assertEqual(url.query['sslmode'], 'verify-full')
        self.assertEqual(url.query['gssencmode'], 'disable')
        self.assertTrue(Path(url.query['sslrootcert']).is_file())
        storage = get_document_storage(configuration=config)
        self.assertEqual((storage.provider, storage.bucket, storage.endpoint),
                         ('r2', 'bb-contas-demo', config.r2_endpoint))

    def test_rejects_wrong_database_even_with_matching_confirmation(self):
        for database in ('bb_contas_ia', 'neondb', 'outro_demo'):
            with self.subTest(database=database), self.assertRaises(seed.ErroSeed):
                self.args.confirmar_remoto = f'{HOST}/{database}'
                self.write_env(DATABASE_URL=f'postgresql://demo:fake@{HOST}/{database}?sslmode=verify-full')
                seed.configurar(self.args)

    def test_rejects_unsafe_database_and_storage_configuration(self):
        for changes in (
            {'DEMO_MODE': 'false'},
            {'DATABASE_URL': f'postgresql://demo:fake@{HOST}/{DATABASE}?sslmode=require'},
            {'DATABASE_URL': f'postgresql://demo:fake@{HOST}/{DATABASE}?sslmode=verify-full&hostaddr=127.0.0.1'},
            {'DATABASE_URL': f'postgresql://demo@{HOST}/{DATABASE}?sslmode=verify-full'},
            {'DATABASE_URL': f'postgresql://demo:fake@{HOST}/{DATABASE}?sslmode=require&sslmode=verify-full'},
            {'DOCUMENT_STORAGE_PROVIDER': 'local'},
            {'R2_BUCKET': 'production'},
            {'R2_SECRET_ACCESS_KEY': ''},
            {'R2_ENDPOINT': 'https://s3.example.org'},
        ):
            with self.subTest(changes=list(changes)), self.assertRaises(seed.ErroSeed):
                self.write_env(**changes)
                seed.configurar(self.args)

    def test_requires_explicit_authorization_confirmation_and_private_file(self):
        self.env.pop('BB_SEED_REMOTO_DEDICADO')
        with self.assertRaises(seed.ErroSeed):
            seed.configurar(self.args)
        self.env['BB_SEED_REMOTO_DEDICADO'] = 'true'
        self.args.confirmar_remoto = None
        with self.assertRaises(seed.ErroSeed):
            seed.configurar(self.args)
        self.args.confirmar_remoto = f'{HOST}/{DATABASE}'
        with patch.dict(seed.os.environ, {'PGHOSTADDR': '127.0.0.1'}), self.assertRaises(seed.ErroSeed):
            seed.configurar(self.args)
        self.env_file.chmod(0o644)
        with self.assertRaises(seed.ErroSeed):
            seed.configurar(self.args)
        self.env_file.chmod(0o600)
        link = self.directory / 'link'
        link.symlink_to(self.env_file)
        self.args.arquivo_ambiente = link
        with self.assertRaises(seed.ErroSeed):
            seed.configurar(self.args)

    def transaction(self):
        session = Mock()
        session.scalar.side_effect = [DATABASE, None]
        session.scalars.return_value = [REVISION]
        sessions = Mock()
        sessions.begin.return_value.__enter__ = Mock(return_value=session)
        sessions.begin.return_value.__exit__ = Mock(return_value=False)
        return sessions, session

    def test_dry_run_only_checks(self):
        url, _, remote = seed.configurar(self.args)
        sessions, session = self.transaction()
        storage = Mock()
        with patch.object(seed, 'popular') as populate:
            self.assertIsNone(seed.executar(sessions, url, storage, self.args))
            populate.assert_not_called()
        self.assertEqual(str(session.execute.call_args_list[0].args[0]), 'SET TRANSACTION READ ONLY')
        self.assertEqual(session.execute.call_count, 2)  # Inclui a seleção do schema.
        session.flush.assert_not_called()
        self.assertFalse(self.args.arquivo_acessos.exists())
        self.assertEqual(storage.mock_calls, [])

    def test_rejects_wrong_actual_database_or_revision_before_writes(self):
        url, _, remote = seed.configurar(self.args)
        self.args.dry_run = False
        for actual, revisions in (('neondb', [REVISION]), (DATABASE, ['old'])):
            sessions, session = self.transaction()
            session.scalar.side_effect = [actual, None]
            session.scalars.return_value = revisions
            with self.subTest(actual=actual, revisions=revisions), self.assertRaises(seed.ErroSeed):
                seed.executar(sessions, url, Mock(), self.args)
            self.assertFalse(self.args.arquivo_acessos.exists())

    def test_body_failure_cleans_acknowledged_uploads_even_if_one_delete_fails(self):
        self.args.dry_run = False
        url, _, remote = seed.configurar(self.args)
        sessions, _ = self.transaction()
        storage = Mock()
        storage.delete.side_effect = [DocumentStorageError('delete failed'), None]

        def fail(session, accesses, store, files, limit):
            files.extend(['first', 'second'])
            raise ValueError('seed failure')

        stderr = StringIO()
        with patch.object(seed, 'popular', side_effect=fail), redirect_stderr(stderr):
            with self.assertRaisesRegex(ValueError, 'seed failure'):
                seed.executar(sessions, url, storage, self.args)
        self.assertEqual([c.args[0] for c in storage.delete.call_args_list], ['second', 'first'])
        self.assertIn('second', stderr.getvalue())
        self.assertTrue(self.args.arquivo_acessos.exists())

    def test_unconfirmed_commit_preserves_uploaded_objects(self):
        self.args.dry_run = False
        url, _, remote = seed.configurar(self.args)
        sessions, _ = self.transaction()
        sessions.begin.return_value.__exit__.side_effect = OSError('connection lost')
        storage = Mock()

        def populate(session, accesses, store, files, limit):
            files.append('uploaded')
            return 1

        stderr = StringIO()
        with patch.object(seed, 'popular', side_effect=populate), redirect_stderr(stderr):
            with self.assertRaises(OSError):
                seed.executar(sessions, url, storage, self.args)
        storage.delete.assert_not_called()
        self.assertIn('uploaded', stderr.getvalue())

    def test_r2_collision_never_becomes_cleanup_candidate(self):
        _, config, _ = seed.configurar(self.args)
        storage = get_document_storage(configuration=config)
        storage._client = Mock()
        storage.client.put_object.side_effect = ClientError({'Error': {'Code': 'PreconditionFailed'}}, 'PutObject')
        image = seed.Image.new('RGB', (10, 10))
        png = BytesIO()
        image.save(png, format='PNG')
        png.seek(0)
        with self.assertRaisesRegex(DocumentStorageError, 'objeto existente preservado'):
            storage.save_new(png, 'fatura.png', 'image/png')
        self.assertEqual(storage.client.put_object.call_args.kwargs['IfNoneMatch'], '*')
        storage.client.delete_object.assert_not_called()

    def test_r2_unconfirmed_upload_reports_key_and_write_id_without_deleting(self):
        _, config, _ = seed.configurar(self.args)
        storage = get_document_storage(configuration=config)
        storage._client = Mock()
        storage.client.put_object.side_effect = EndpointConnectionError(endpoint_url=config.r2_endpoint)
        png = BytesIO()
        seed.Image.new('RGB', (10, 10)).save(png, format='PNG')
        png.seek(0)
        with self.assertRaises(DocumentStorageError) as failure:
            storage.save_new(png, 'fatura.png', 'image/png')
        request = storage.client.put_object.call_args.kwargs
        self.assertIn(request['Key'], str(failure.exception))
        self.assertIn(request['Metadata']['write-id'], str(failure.exception))
        storage.client.delete_object.assert_not_called()

    def test_local_collision_preserves_existing_file(self):
        storage = LocalDocumentStorage(str(self.directory))
        existing = self.directory / 'existing.png'
        existing.write_bytes(b'preexisting')
        png = BytesIO()
        seed.Image.new('RGB', (10, 10)).save(png, format='PNG')
        png.seek(0)
        with patch('app.processing.storage.uuid4', return_value=SimpleNamespace(hex='existing')):
            with self.assertRaises(FileExistsError):
                storage.save(png, 'fatura.png', 'image/png')
        self.assertEqual(existing.read_bytes(), b'preexisting')

    def test_idempotency_with_real_records_and_document_services(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        _, config, _ = seed.configurar(self.args)
        storage = get_document_storage(configuration=config)
        storage._client = Mock()
        accesses = seed.credenciais(self.args.arquivo_acessos, criar=True)
        ufs_originais = {'PE', 'DF', 'MG', 'GO', 'SP'}
        agencias_originais = {uf: agencias for uf, agencias in seed.AGENCIAS.items() if uf in ufs_originais}
        perfis_originais = {
            matricula: (nome, cargo, funcao, tuple(p for p in prefixos if p[:2] in ufs_originais), limite)
            for matricula, (nome, cargo, funcao, prefixos, limite) in seed.PERFIS.items()
        }

        def snapshot(session, model, ids=None):
            query = select(model.__table__)
            pk = tuple(model.__table__.primary_key)
            rows = {tuple(row[column] for column in pk): dict(row)
                    for row in session.execute(query).mappings()}
            return rows if ids is None else {key: row for key, row in rows.items() if key in ids}

        with Session(engine, autoflush=False) as session:
            with session.begin(), patch.object(seed, 'AGENCIAS', agencias_originais), patch.object(seed, 'PERFIS', perfis_originais):
                files = []
                self.assertEqual(seed.popular(session, accesses, storage, files), 100)
                for user in session.scalars(select(seed.Usuario).filter_by(funcao='checker')):
                    user.funcao = 'maker checker'
                session.flush()
                modelos = (Documento, ExtracaoInteligente, Prefixo, CredencialDemo,
                           seed.Usuario, seed.UsuarioPrefixo, seed.Alcada)
                originais = {modelo: snapshot(session, modelo) for modelo in modelos}
                self.assertEqual(len(originais[Prefixo]), 25)

            for tamanho in (17, 43, 40):
                with session.begin():
                    self.assertEqual(seed.popular(session, accesses, storage, files, tamanho), tamanho)

            with session.begin():
                second_run = []
                self.assertEqual(seed.popular(session, accesses, storage, second_run), 0)
                self.assertEqual(second_run, [])
                for modelo, dados in originais.items():
                    self.assertEqual(snapshot(session, modelo, dados), dados)
                self.assertEqual(session.scalar(select(func.count()).select_from(Prefixo)), 50)
                self.assertEqual(session.scalar(select(func.count()).select_from(seed.UsuarioPrefixo)),
                                 len(originais[seed.UsuarioPrefixo]) + 50)
                extracoes = session.scalars(select(ExtracaoInteligente)).all()
                self.assertEqual(len(extracoes), 200)
                distribuicao = Counter()
                for extracao in extracoes:
                    self.assertEqual(extracao.situacao_validacao, 'confirmada_checker')
                    decisao = evento(extracao, 'DECISAO_CHECKER')
                    self.assertNotEqual(decisao['id_usuario'], extracao.documento.id_usuario_contexto)
                    campos = {c['campo']: c['valor'] for c in decisao['campos']}
                    distribuicao[campos['uf'], campos['unidade_consumo']] += 1
                self.assertEqual(distribuicao, {(uf, unidade): 10 for uf in seed.AGENCIAS for unidade in ('m3', 'kWh')})
                self.assertEqual(set(session.execute(select(Documento.storage_provider, Documento.storage_key))),
                                 {('r2', key) for key in files})
                self.assertEqual(financeiro(Consulta(), session)['kpis']['faturas']['valor'], 200)
                norte = Consulta(regiao='Norte')
                self.assertEqual(financeiro(norte, session)['kpis']['faturas']['valor'], 40)
                relatorio = consumo(norte, session)
                self.assertEqual(len(relatorio['linhas']), 40)
                self.assertEqual({item['nome'] for item in relatorio['comparativos']['estado']}, {'AM', 'PA'})
                self.assertEqual(relatorio['comparativos']['regiao'], [{'nome': 'Norte', **relatorio['totais']}])

        self.assertEqual(storage.client.put_object.call_count, 200)
        for call, key in zip(storage.client.put_object.call_args_list, files, strict=True):
            request = call.kwargs
            self.assertEqual(request['Bucket'], 'bb-contas-demo')
            self.assertEqual(request['Key'], key)
            self.assertEqual(request['IfNoneMatch'], '*')
            with seed.Image.open(BytesIO(request['Body'])) as imagem:
                imagem.verify()
