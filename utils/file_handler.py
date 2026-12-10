import asyncio
import bz2
import gzip
import lzma
import os
import random
import re
import shutil
import subprocess
import tarfile
import zipfile

import py7zr
import pyzipper
import rarfile

from config import DOWNLOAD_DIR
from utils.helpers import get_file_extension, is_archive_file, format_size

# Optional command line tools (installed by the Dockerfile). They handle the
# archives Python libraries can't (Deflate64 ZIPs, newer RAR versions, ...).
SEVEN_ZIP = shutil.which("7z") or shutil.which("7zz") or shutil.which("7za")
UNRAR = shutil.which("unrar") or shutil.which("unar") or shutil.which("bsdtar")

TAR_EXTS = {"tar", "tgz", "tbz2", "txz"}
SINGLE_FILE_EXTS = {"gz": gzip.open, "bz2": bz2.open, "xz": lzma.open}

# Space kept free on disk while extracting
DISK_MARGIN = 50 * 1024 * 1024


class ExtractError(Exception):
    """An error with a message that can be shown to the user."""


def _wrong_password():
    return ExtractError("❌ Wrong password, or the archive is damaged.")


def _password_needed():
    return ExtractError(
        "🔐 This archive is password protected.\n\n"
        "Reply to the file with: `/unzip \"your_password\"`"
    )


def safe_name(name, fallback="file"):
    """File name without folders or characters that break paths"""
    name = os.path.basename(str(name or "").replace("\\", "/"))
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]', "_", name).strip(" .")
    return name[:200] or fallback


async def download_file(client, message, progress_callback=None):
    """
    Download file from message with unique naming
    Returns: (file_path, file_size, file_name)
    """
    file = message.document or message.video or message.audio
    if not file:
        return None, None, None

    file_name = safe_name(getattr(file, 'file_name', None), f'file_{message.id}')
    file_size = file.file_size

    os.makedirs(DOWNLOAD_DIR, exist_ok=True)

    # Unique name: chatid_random_originalname
    owner = message.from_user.id if getattr(message, 'from_user', None) else message.chat.id
    unique_filename = f"{owner}_{random.randint(10000, 99999)}_{file_name}"

    file_path = await client.download_media(
        message,
        file_name=os.path.join(DOWNLOAD_DIR, unique_filename),
        progress=progress_callback
    )

    return file_path, file_size, file_name


def _check_space(needed, folder):
    if not needed:
        return
    free = shutil.disk_usage(folder).free
    if needed > free - DISK_MARGIN:
        raise ExtractError(
            "❌ Not enough space on the server to extract this archive.\n\n"
            f"Needs: {format_size(needed)}\nFree: {format_size(max(0, free - DISK_MARGIN))}"
        )


def _run_7z(file_path, password, extract_dir):
    """Extract with the 7z command line tool. Returns True if it worked."""
    if not SEVEN_ZIP:
        return False
    result = subprocess.run(
        [SEVEN_ZIP, "x", "-y", "-bd", f"-p{password or ''}", f"-o{extract_dir}", file_path],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
    )
    output = result.stdout.lower()
    if result.returncode == 0:
        return True
    if "wrong password" in output or "can not open encrypted archive" in output:
        raise _password_needed() if not password else _wrong_password()
    raise ExtractError(f"❌ Could not extract this archive.\n\n{result.stdout.strip()[-500:]}")


def _extract_zip(file_path, password, extract_dir):
    try:
        with pyzipper.AESZipFile(file_path, 'r') as zf:
            infos = zf.infolist()
            _check_space(sum(i.file_size for i in infos), extract_dir)
            if any(i.flag_bits & 0x1 for i in infos) and not password:
                raise _password_needed()
            if password:
                zf.setpassword(password.encode('utf-8'))
            zf.extractall(extract_dir)
    except ExtractError:
        raise
    except RuntimeError as e:
        text = str(e).lower()
        if "password" in text or "encrypted" in text:
            raise _password_needed() if not password else _wrong_password()
        raise ExtractError(f"❌ Extraction error: {e}")
    except NotImplementedError:
        # e.g. Deflate64 (Windows "Send to → Compressed folder" for big files)
        if _run_7z(file_path, password, extract_dir):
            return
        raise ExtractError(
            "❌ This ZIP file uses a compression method that isn't supported.\n\n"
            "Try re-compressing it as a normal ZIP or as .7z."
        )
    except (zipfile.BadZipFile, pyzipper.BadZipFile) as e:
        if password and "crc" in str(e).lower():
            raise _wrong_password()
        raise ExtractError("❌ File is corrupted or not a valid ZIP file.")


def _extract_rar(file_path, password, extract_dir):
    try:
        with rarfile.RarFile(file_path) as rf:
            if password:
                rf.setpassword(password)
            elif rf.needs_password():
                raise _password_needed()
            infos = rf.infolist()
            _check_space(sum(i.file_size or 0 for i in infos), extract_dir)
            rf.extractall(extract_dir)
    except ExtractError:
        raise
    except rarfile.NeedFirstVolume:
        raise ExtractError("❌ This is part of a multi-part RAR. Send the first part (.part1.rar) instead.")
    except rarfile.PasswordRequired:
        raise _password_needed()
    except (rarfile.RarWrongPassword, rarfile.RarCRCError):
        raise _password_needed() if not password else _wrong_password()
    except rarfile.RarCannotExec:
        if _run_7z(file_path, password, extract_dir):
            return
        raise ExtractError(
            "❌ RAR extraction is not available on this server (the `unrar` tool is missing).\n"
            "Admin: deploy with the included Dockerfile to enable RAR support."
        )
    except rarfile.NotRarFile:
        raise ExtractError("❌ File is corrupted or not a valid RAR file.")
    except rarfile.Error as e:
        if password:
            raise _wrong_password()
        raise ExtractError(f"❌ RAR error: {e}")


def _extract_7z(file_path, password, extract_dir):
    try:
        with py7zr.SevenZipFile(file_path, mode='r', password=password or None) as sz:
            if sz.needs_password() and not password:
                raise _password_needed()
            try:
                _check_space(sz.archiveinfo().uncompressed, extract_dir)
            except ExtractError:
                raise
            except Exception:
                pass
            sz.extractall(path=extract_dir)
    except ExtractError:
        raise
    except py7zr.exceptions.PasswordRequired:
        raise _password_needed()
    except py7zr.exceptions.UnsupportedCompressionMethodError:
        shutil.rmtree(extract_dir, ignore_errors=True)
        os.makedirs(extract_dir, exist_ok=True)
        if _run_7z(file_path, password, extract_dir):
            return
        raise ExtractError("❌ This 7z file uses a compression method that isn't supported.")
    except (py7zr.exceptions.Bad7zFile, py7zr.exceptions.CrcError, lzma.LZMAError,
            py7zr.exceptions.DecompressionError, ValueError) as e:
        if password or "password" in str(e).lower():
            raise _password_needed() if not password else _wrong_password()
        raise ExtractError("❌ File is corrupted or not a valid 7z file.")


def _extract_tar(file_path, extract_dir):
    with tarfile.open(file_path, 'r:*') as tar:
        try:
            tar.extractall(extract_dir, filter='data')
        except TypeError:  # Python without extraction filters
            tar.extractall(extract_dir)


def _extract_single(file_path, ext, extract_dir, original_name):
    """A plain .gz / .bz2 / .xz file that holds one file (not a tar)"""
    out_name = safe_name(original_name or os.path.basename(file_path))
    if out_name.lower().endswith("." + ext):
        out_name = out_name[:-(len(ext) + 1)] or "file"
    with SINGLE_FILE_EXTS[ext](file_path, 'rb') as src, open(os.path.join(extract_dir, out_name), 'wb') as dst:
        shutil.copyfileobj(src, dst, 1024 * 1024)


def _extract_sync(file_path, password, extract_dir, ext, original_name):
    if ext == 'zip':
        _extract_zip(file_path, password, extract_dir)
    elif ext == 'rar':
        _extract_rar(file_path, password, extract_dir)
    elif ext == '7z':
        _extract_7z(file_path, password, extract_dir)
    elif ext in TAR_EXTS:
        try:
            _extract_tar(file_path, extract_dir)
        except tarfile.ReadError:
            raise ExtractError("❌ File is corrupted or not a valid TAR archive.")
        except tarfile.TarError as e:
            raise ExtractError(f"❌ This archive is damaged or contains unsafe paths ({e}).")
    elif ext in SINGLE_FILE_EXTS:
        try:
            _extract_tar(file_path, extract_dir)  # .tar.gz / .tar.bz2 / .tar.xz
        except tarfile.ReadError:
            # Not a tar inside: a single compressed file
            shutil.rmtree(extract_dir, ignore_errors=True)
            os.makedirs(extract_dir, exist_ok=True)
            try:
                _extract_single(file_path, ext, extract_dir, original_name)
            except (OSError, EOFError, lzma.LZMAError) as e:
                raise ExtractError(f"❌ File is corrupted or not a valid .{ext} file ({e}).")
        except tarfile.TarError as e:
            raise ExtractError(f"❌ This archive is damaged or contains unsafe paths ({e}).")
    else:
        raise ExtractError(f"❌ Unsupported archive format: .{ext}")


async def extract_archive(file_path, password=None, original_name=None):
    """
    Extract an archive into its own folder (in a thread, so the bot stays responsive)
    Returns: (success: bool, extracted_dir: str, error_msg: str)
    """
    ext = get_file_extension(original_name or os.path.basename(file_path))
    extract_dir = os.path.join(DOWNLOAD_DIR, f"ext_{random.randint(100000, 999999)}")
    os.makedirs(extract_dir, exist_ok=True)

    try:
        await asyncio.to_thread(_extract_sync, file_path, password, extract_dir, ext, original_name)
    except ExtractError as e:
        shutil.rmtree(extract_dir, ignore_errors=True)
        return False, None, str(e)
    except OSError as e:
        shutil.rmtree(extract_dir, ignore_errors=True)
        if getattr(e, "errno", None) == 28:
            return False, None, "❌ Not enough space on the server to extract this archive."
        return False, None, f"❌ Error: {e}"
    except Exception as e:
        shutil.rmtree(extract_dir, ignore_errors=True)
        return False, None, f"❌ Error: {e}"

    if not any(files for _, _, files in os.walk(extract_dir)):
        shutil.rmtree(extract_dir, ignore_errors=True)
        return False, None, "❌ Archive is empty (no files inside)."

    return True, extract_dir, None


def _natural_key(path):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", path)]


async def get_all_files(directory, max_files=None):
    """
    All files in the folder (sub-folders included), in natural order
    Returns: list of file paths
    """
    files = []
    for root, dirs, filenames in os.walk(directory):
        dirs.sort(key=_natural_key)
        for filename in filenames:
            path = os.path.join(root, filename)
            if os.path.isfile(path) and not os.path.islink(path):
                files.append(path)
    files.sort(key=lambda p: _natural_key(os.path.relpath(p, directory)))
    return files[:max_files] if max_files else files


async def cleanup_files(paths):
    """Delete files and directories"""
    for path in paths:
        if not path:
            continue
        try:
            if os.path.isfile(path):
                os.remove(path)
            elif os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
        except Exception as e:
            print(f"Error cleaning up {path}: {e}")


async def validate_file_type(filename):
    """Check if file is a supported archive"""
    return is_archive_file(filename)


async def get_file_info(file_path):
    """Get file information"""
    if not os.path.exists(file_path):
        return None

    stat = os.stat(file_path)
    return {
        'size': stat.st_size,
        'name': os.path.basename(file_path),
        'path': file_path
    }
