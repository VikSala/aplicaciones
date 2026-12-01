"""Adjuntos temporales privados y envío S3 en cola DESPUÉS del cierre.

No se crea un ir.attachment mientras el parte sea editable. Los metadatos
se guardan en PostgreSQL, el archivo temporal en data_dir, nunca db_datas.
"""

import hashlib
import logging
import os
import re
from datetime import timedelta
from pathlib import Path

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import config

_logger = logging.getLogger(__name__)
TEMP_KEY = re.compile(r"^[0-9a-f]{32}$")
MAX_FILE_SIZE = 200 * 1024 * 1024  # 200 MiB. También requiere límite acorde en proxy.
MAX_FILES = 30
MAX_TOTAL = 1024 * 1024 * 1024

# Lista cerrada de multimedia: no HTML, SVG, JS, ejecutables, archivos ZIP.
EXT_MIME = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
    ".webp": "image/webp", ".gif": "image/gif", ".heic": "image/heic",
    ".heif": "image/heif", ".bmp": "image/bmp",
    ".mp4": "video/mp4", ".mov": "video/quicktime", ".m4v": "video/x-m4v",
    ".webm": "video/webm", ".3gp": "video/3gpp", ".mkv": "video/x-matroska",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac",
    ".wav": "audio/wav", ".ogg": "audio/ogg", ".opus": "audio/ogg",
    ".flac": "audio/flac",
}


def _valid_magic(extension, head):
    """Comprobación de firmas básicas para impedir archivos no multimedia."""
    if extension in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if extension == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if extension == ".gif":
        return head.startswith((b"GIF87a", b"GIF89a"))
    if extension == ".webp":
        return head.startswith(b"RIFF") and head[8:12] == b"WEBP"
    if extension == ".bmp":
        return head.startswith(b"BM")
    if extension in (".heic", ".heif", ".mp4", ".mov", ".m4v", ".3gp", ".m4a"):
        return head[4:8] == b"ftyp"
    if extension in (".mkv", ".webm"):
        return head.startswith(b"\x1a\x45\xdf\xa3")
    if extension == ".mp3":
        return head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 255 and head[1] & 0xE0 == 0xE0)
    if extension == ".aac":
        return len(head) >= 2 and head[0] == 255 and head[1] & 0xF0 == 0xF0
    if extension in (".ogg", ".opus"):
        return head.startswith(b"OggS")
    if extension == ".flac":
        return head.startswith(b"fLaC")
    if extension == ".wav":
        return head.startswith(b"RIFF") and head[8:12] == b"WAVE"
    return False


def staging_dir(dbname):
    # Carpeta privada por base de datos. Debe estar en un volumen persistente
    # y compartido si el cron y los workers usan máquinas diferentes.
    db_folder = hashlib.sha256(dbname.encode("utf-8")).hexdigest()[:24]
    root = Path(config["data_dir"]).resolve() / "optima_work_report_staging" / db_folder
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    return root


def staging_path(dbname, key):
    if not key or not TEMP_KEY.fullmatch(key):
        raise ValueError("Identificador temporal no válido.")
    return staging_dir(dbname) / key


def defer_file_cleanup(env, key):
    """Nunca borrar el temporal antes del commit de PostgreSQL."""
    if not key:
        return
    name = env.cr.dbname

    def clean():
        try:
            staging_path(name, key).unlink(missing_ok=True)
        except OSError:
            _logger.exception("No se pudo borrar un temporal tras commit: %s", key)

    env.cr.postcommit.add(clean)


def _s3_context(attachment_model):
    """Solo se transfiere si el S3 del módulo instalado está realmente operativo."""
    if not attachment_model._is_s3_write_enabled():
        raise UserError(_("Las escrituras S3 están deshabilitadas en este entorno."))
    if attachment_model._storage() != "file":
        raise UserError(_("El almacenamiento de adjuntos de Odoo no está en modo filestore."))
    client, bucket = attachment_model._get_s3_client()
    return client, bucket


def _head_verified(client, bucket, key, size):
    try:
        response = client.head_object(Bucket=bucket, Key=key)
        return int(response["ContentLength"]) == size
    except Exception:
        return False


class EmployeeWorkReportMedia(models.Model):
    _name = "employee.work.report.media"
    _description = "Multimedia temporal del parte de trabajo"
    _order = "id"

    report_id = fields.Many2one("employee.work.report", required=True, index=True, ondelete="cascade")
    name = fields.Char(string="Archivo", required=True)
    mimetype = fields.Char(string="Tipo MIME", required=True)
    size_bytes = fields.Integer(string="Tamaño", required=True)
    sha1 = fields.Char(string="SHA1", required=True, size=40)
    sha256 = fields.Char(string="SHA256", required=True, size=64)
    temp_key = fields.Char(string="Identificador temporal", copy=False, readonly=True, index=True)
    state = fields.Selection([
        ("pending", "Pendiente"), ("uploading", "Subiendo"),
        ("uploaded", "En S3"), ("error", "Error de subida"),
    ], string="Estado S3", required=True, default="pending", index=True, readonly=True)
    attachment_id = fields.Many2one("ir.attachment", readonly=True, copy=False, ondelete="set null")
    uploaded_at = fields.Datetime(string="Subido a S3", readonly=True)
    attempts = fields.Integer(string="Intentos", readonly=True, default=0)
    next_retry_at = fields.Datetime(string="Próximo intento", readonly=True)
    error = fields.Text(string="Último error", readonly=True)
    uploaded_by_id = fields.Many2one("hr.employee", string="Añadido por", readonly=True)

    @api.constrains("size_bytes", "mimetype", "sha1", "sha256")
    def _check_metadata(self):
        for row in self:
            if not (0 < row.size_bytes <= MAX_FILE_SIZE):
                raise ValidationError(_("Tamaño de multimedia fuera del límite permitido."))
            if row.mimetype not in EXT_MIME.values():
                raise ValidationError(_("Tipo de archivo multimedia no permitido."))
            if not re.fullmatch(r"[0-9a-f]{40}", row.sha1 or ""):
                raise ValidationError(_("Checksum SHA1 de adjunto inválido."))
            if not re.fullmatch(r"[0-9a-f]{64}", row.sha256 or ""):
                raise ValidationError(_("Checksum SHA256 de adjunto inválido."))

    def unlink(self):
        # La vista móvil solo borra borradores; administradores también pueden
        # borrar la línea, pero no se elimina un objeto S3 ya referenciado.
        keys = [row.temp_key for row in self if row.temp_key]
        res = super().unlink()
        for key in keys:
            defer_file_cleanup(self.env, key)
        return res

    @api.model
    def _cron_upload_pending(self):
        """Máximo UN archivo por ejecución. Se puede reintentar sin duplicarlo.

        LOCK SKIP LOCKED evita que varios workers suban el mismo multimedia.
        Los archivos están vinculados a la tarea *después* de confirmarse S3.
        """
        now = fields.Datetime.now()
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))", (
            "optima_work_report_s3_single_upload",))
        if not self.env.cr.fetchone()[0]:
            return False
        self.env.cr.execute("""
            SELECT media.id FROM employee_work_report_media media
            JOIN employee_work_report report ON report.id = media.report_id
            WHERE report.state = 'closed'
              AND media.state IN ('pending', 'error')
              AND (media.next_retry_at IS NULL OR media.next_retry_at <= %s)
            ORDER BY report.work_date, media.id
            FOR UPDATE OF media SKIP LOCKED LIMIT 1
        """, (now,))
        result = self.env.cr.fetchone()
        if result:
            row = self.sudo().browse(result[0])
            try:
                with self.env.cr.savepoint():
                    row._upload_one()
            except Exception as exc:
                _logger.exception("No se pudo subir a S3 el multimedia %s", row.id)
                with self.env.cr.savepoint():
                    attempts = row.attempts + 1
                    row.write({
                        "state": "error", "attempts": attempts,
                        "error": "%s: %s" % (type(exc).__name__, str(exc)[:400]),
                        "next_retry_at": now + timedelta(minutes=min(360, 5 * (2 ** min(attempts - 1, 6)))),
                    })
        # Se limpian temporales de subidas confirmadas en transacciones PREVIAS:
        # jamás se elimina el único original antes del commit que marca S3.
        confirmed = self.sudo().search([
            ("state", "=", "uploaded"), ("temp_key", "!=", False),
        ], order="id", limit=5)
        for row in confirmed:
            try:
                with self.env.cr.savepoint():
                    row._cleanup_confirmed()
            except Exception:
                _logger.exception("Error limpiando temporal multimedia %s", row.id)
        return True

    @api.model
    def _cron_cleanup_orphan_staging(self):
        """Elimina temporales huérfanos (p. ej., borrado de un parte vía SQL).

        Nunca toca archivos recientes: un POST podría estar escribiéndolos.
        """
        import time
        folder = staging_dir(self.env.cr.dbname)
        seen = 0
        for path in folder.iterdir():
            if seen >= 200:
                break
            if not path.is_file() or not TEMP_KEY.fullmatch(path.name):
                continue
            if time.time() - path.stat().st_mtime < 48 * 3600:
                continue
            if self.sudo().search_count([("temp_key", "=", path.name)]):
                continue
            try:
                path.unlink()
                seen += 1
            except OSError:
                _logger.exception("No se pudo limpiar temporal huérfano %s", path.name)
        return True

    def _upload_one(self):
        self.ensure_one()
        if self.report_id.state != "closed":
            raise UserError(_("No se puede subir a S3 un parte todavía editable."))
        attachment_model = self.env["ir.attachment"].sudo()
        client, bucket = _s3_context(attachment_model)
        source = staging_path(self.env.cr.dbname, self.temp_key)
        if not source.is_file() or source.stat().st_size != self.size_bytes:
            raise UserError(_("Archivo temporal no disponible o incompleto."))
        sha1 = hashlib.sha1()
        sha256 = hashlib.sha256()
        with open(source, "rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                sha1.update(block)
                sha256.update(block)
        if sha1.hexdigest() != self.sha1 or sha256.hexdigest() != self.sha256:
            raise UserError(_("El archivo temporal ha cambiado desde su recepción."))
        # Odoo usa checksum SHA1 repartido en subcarpetas para store_fname.
        store_fname = "%s/%s" % (self.sha1[:2], self.sha1)
        s3_key = attachment_model._s3_key(store_fname)
        if not _head_verified(client, bucket, s3_key, self.size_bytes):
            # upload_file usa multipart según el tamaño y nunca carga el
            # vídeo completo a RAM ni crea un adjunto en PostgreSQL.
            client.upload_file(
                str(source), bucket, s3_key,
                ExtraArgs={"ContentType": self.mimetype, "Metadata": {"sha256": self.sha256}},
            )
        if not _head_verified(client, bucket, s3_key, self.size_bytes):
            raise UserError(_("S3 no ha confirmado el tamaño del archivo subido."))
        attached = self.attachment_id.exists()
        if not attached:
            # El core Odoo 18 elimina store_fname/checksum/file_size al usar
            # ir.attachment.create(), así que se crea primero el registro de
            # metadatos y se completa el puntero S3 mediante SQL controlado.
            attached = attachment_model.create({
                "name": self.name, "type": "binary", "mimetype": self.mimetype,
                "res_model": "project.task", "res_id": self.report_id.task_id.id,
                "public": False,
            })
            self.env.cr.execute("""
                UPDATE ir_attachment SET store_fname=%s, checksum=%s,
                     file_size=%s, db_datas=NULL, index_content=NULL
                 WHERE id=%s
            """, (store_fname, self.sha1, self.size_bytes, attached.id))
            attached.invalidate_recordset(["store_fname", "checksum", "file_size", "db_datas", "index_content"])
        elif attached.res_model != "project.task" or attached.res_id != self.report_id.task_id.id:
            # Si se corrigió el PV antes del cierre, se toma su tarea definitiva.
            attached.write({"res_model": "project.task", "res_id": self.report_id.task_id.id})
        self.write({
            "state": "uploaded", "attachment_id": attached.id,
            "uploaded_at": fields.Datetime.now(), "error": False, "next_retry_at": False,
            "attempts": self.attempts + 1,
        })

    def _cleanup_confirmed(self):
        self.ensure_one()
        attached = self.attachment_id.exists()
        if not attached or not attached.store_fname:
            return
        attachments = self.env["ir.attachment"].sudo()
        client, bucket = _s3_context(attachments)
        if not _head_verified(client, bucket, attachments._s3_key(attached.store_fname), self.size_bytes):
            # Un limpiador S3 podría haber actuado antes del commit del
            # metadato. Recuperar desde el temporal en vez de borrarlo.
            self.write({
                "state": "error", "error": "El objeto no está disponible en S3 tras el archivado.",
                "next_retry_at": fields.Datetime.now() + timedelta(minutes=5),
            })
            return
        key = self.temp_key
        self.write({"temp_key": False})
        defer_file_cleanup(self.env, key)


class IrAttachmentRecovery(models.Model):
    """Recupera también adjuntos locales de Odoo que el plugin S3 dejó pendientes."""
    _inherit = "ir.attachment"

    optima_s3_recovery_error = fields.Char(string="Error de recuperación S3", readonly=True)
    optima_s3_recovery_attempts = fields.Integer(string="Intentos recuperación S3", readonly=True)
    optima_s3_recovery_next_at = fields.Datetime(string="Reintentar recuperación S3", readonly=True)

    @api.model
    def _cron_recover_local_s3(self):
        """Una subida por ejecución con cursor circular y reintento persistente."""
        model = self.sudo()
        try:
            client, bucket = _s3_context(model)
        except Exception as exc:
            _logger.warning("Recuperación S3 pospuesta: %s", exc)
            return False
        now = fields.Datetime.now()
        self.env.cr.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s))", (
            "optima_work_report_s3_single_upload",))
        if not self.env.cr.fetchone()[0]:
            return False
        retry = model.search([
            ("optima_s3_recovery_error", "!=", False),
            ("optima_s3_recovery_next_at", "<=", now),
            ("store_fname", "!=", False),
        ], limit=1, order="optima_s3_recovery_next_at, id")
        candidate = None
        if retry and retry._should_use_s3():
            candidate = retry
        else:
            icp = self.env["ir.config_parameter"].sudo()
            try:
                cursor = int(icp.get_param("hr_employee_work_report.s3_rescue_cursor", "0"))
            except (TypeError, ValueError):
                cursor = 0
            batch = model.search([
                ("id", ">", cursor), ("type", "=", "binary"),
                ("store_fname", "!=", False),
            ], limit=250, order="id")
            if not batch:
                icp.set_param("hr_employee_work_report.s3_rescue_cursor", "0")
                return True
            # Avanzar al candidato y no al final del lote, para evitar que
            # un adjunto con posición posterior quede sin visitar en este ciclo.
            for row in batch:
                if (row.optima_s3_recovery_next_at and row.optima_s3_recovery_next_at > now):
                    continue
                if row._should_use_s3() and os.path.isfile(model._full_path(row.store_fname)):
                    candidate = row
                    break
            icp.set_param("hr_employee_work_report.s3_rescue_cursor", str(
                candidate.id if candidate else batch[-1].id))
        if not candidate:
            return True
        if not candidate.store_fname or not candidate._should_use_s3():
            return True
        local_path = model._full_path(candidate.store_fname)
        if not os.path.isfile(local_path):
            candidate.write({"optima_s3_recovery_error": False, "optima_s3_recovery_next_at": False})
            return True
        try:
            expected = os.path.getsize(local_path)
            key = model._s3_key(candidate.store_fname)
            if not _head_verified(client, bucket, key, expected):
                client.upload_file(local_path, bucket, key)
            if not _head_verified(client, bucket, key, expected):
                raise UserError(_("S3 no ha confirmado el archivo local recuperado."))
            # Conservar local si comparte hash con recursos excluidos de S3.
            shared = model.search([("store_fname", "=", candidate.store_fname),
                                   ("id", "!=", candidate.id)], limit=101)
            if len(shared) <= 100 and not any(not row._should_use_s3() for row in shared):
                os.unlink(local_path)
            candidate.write({
                "optima_s3_recovery_error": False,
                "optima_s3_recovery_next_at": False,
            })
        except Exception as exc:
            _logger.exception("Fallo recuperando adjunto local a S3: %s", candidate.id)
            attempts = candidate.optima_s3_recovery_attempts + 1
            candidate.write({
                "optima_s3_recovery_error": str(exc)[:250],
                "optima_s3_recovery_attempts": attempts,
                "optima_s3_recovery_next_at": now + timedelta(
                    minutes=min(1440, 15 * (2 ** min(attempts - 1, 6)))),
            })
        return True
