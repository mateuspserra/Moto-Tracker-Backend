import io
import os
import re
import tempfile
import unicodedata
from threading import Lock

from flask import Blueprint, current_app, jsonify, request

from auth import jwt_required

ocr_bp = Blueprint('ocr', __name__)

_PADDLE_READER = None
_PADDLE_READER_LOCK = Lock()
_MAX_UPLOAD_BYTES = int(os.environ.get('PADDLE_OCR_MAX_UPLOAD_BYTES', str(8 * 1024 * 1024)))
_GENERIC_OCR_UNAVAILABLE_ERROR = 'Servico de OCR indisponivel no momento.'
_GENERIC_OCR_INTERNAL_ERROR = 'Falha interna ao processar OCR.'


def _normalize_mode(raw_value) -> str:
    value = str(raw_value or '').strip().lower()
    if value in {'odometer', 'odo', 'odometro', 'hodometro'}:
        return 'odometer'
    return 'trip'


def _detect_image_signature(image_bytes: bytes) -> str | None:
    if image_bytes.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if image_bytes.startswith(b'\xff\xd8\xff'):
        return 'jpeg'
    if image_bytes[:4] == b'RIFF' and image_bytes[8:12] == b'WEBP':
        return 'webp'
    if image_bytes.startswith((b'GIF87a', b'GIF89a')):
        return 'gif'
    if image_bytes.startswith(b'BM'):
        return 'bmp'
    if len(image_bytes) >= 12 and image_bytes[4:8] == b'ftyp':
        brand = image_bytes[8:12]
        if brand in {b'heic', b'heix', b'hevc', b'hevx', b'mif1', b'msf1'}:
            return 'heic'
    return None


def _is_supported_image_upload(upload, image_bytes: bytes) -> tuple[bool, str | None]:
    mimetype = str(getattr(upload, 'mimetype', '') or '').split(';', 1)[0].strip().lower()
    if mimetype and not mimetype.startswith('image/'):
        return False, 'Tipo de arquivo nao suportado. Envie uma imagem valida.'

    if not _detect_image_signature(image_bytes):
        return False, 'Arquivo de imagem invalido.'

    return True, None


def _fold_text(text: str) -> str:
    return ''.join(
        char for char in unicodedata.normalize('NFKD', str(text or ''))
        if not unicodedata.combining(char)
    ).upper()


def _digitize_text(text: str) -> str:
    mapping = {
        'O': '0',
        'D': '0',
        'Q': '0',
        'I': '1',
        'L': '1',
        '|': '1',
        '!': '1',
        'S': '5',
        '$': '5',
        'B': '8',
        'Z': '2',
        ':': '.',
        ';': '.',
        ',': '.',
    }
    return ''.join(mapping.get(char, char) for char in _fold_text(text))


def _format_value(value: float, mode: str) -> str:
    if mode == 'trip':
        return f'{value:.1f}'
    if float(value).is_integer():
        return str(int(round(value)))
    return f'{value:.1f}'


def _bbox_from_poly(poly):
    if not poly:
        return None

    xs = []
    ys = []
    for point in poly:
        if isinstance(point, (list, tuple)) and len(point) >= 2:
            try:
                xs.append(float(point[0]))
                ys.append(float(point[1]))
            except (TypeError, ValueError):
                continue

    if not xs or not ys:
        return None

    return {
        'left': min(xs),
        'right': max(xs),
        'top': min(ys),
        'bottom': max(ys),
    }


def _line_center_y(line) -> float:
    bbox = line.get('bbox') or {}
    return (float(bbox.get('top', 0)) + float(bbox.get('bottom', 0))) / 2


def _line_center_x(line) -> float:
    bbox = line.get('bbox') or {}
    return (float(bbox.get('left', 0)) + float(bbox.get('right', 0))) / 2


def _line_height(line) -> float:
    bbox = line.get('bbox') or {}
    return max(1.0, float(bbox.get('bottom', 0)) - float(bbox.get('top', 0)))


def _extract_lines_from_prediction(prediction_result):
    lines = []

    for page_result in prediction_result or []:
        payload = getattr(page_result, 'json', None)
        if isinstance(payload, dict):
            texts = payload.get('rec_texts') or []
            scores = payload.get('rec_scores') or []
            polys = payload.get('dt_polys') or []

            for index, text in enumerate(texts):
                lines.append({
                    'text': str(text or '').strip(),
                    'score': float(scores[index]) if index < len(scores) else 0.0,
                    'bbox': _bbox_from_poly(polys[index]) if index < len(polys) else None,
                })
            continue

        if not isinstance(page_result, list):
            continue

        for item in page_result:
            if not isinstance(item, (list, tuple)) or len(item) < 2:
                continue

            bbox = _bbox_from_poly(item[0] if isinstance(item[0], (list, tuple)) else None)
            text_info = item[1]
            if isinstance(text_info, (list, tuple)) and text_info:
                text = str(text_info[0] or '').strip()
                score = float(text_info[1]) if len(text_info) > 1 else 0.0
            else:
                text = str(text_info or '').strip()
                score = 0.0

            lines.append({
                'text': text,
                'score': score,
                'bbox': bbox,
            })

    return [line for line in lines if line['text']]


def _cluster_rows(lines):
    if not lines:
        return []

    ordered = sorted(lines, key=lambda line: (_line_center_y(line), _line_center_x(line)))
    rows = []
    current = []
    current_y = None

    for line in ordered:
        line_y = _line_center_y(line)
        if not current:
            current = [line]
            current_y = line_y
            continue

        threshold = max(14.0, (sum(_line_height(item) for item in current) / len(current)) * 0.8)
        if abs(line_y - current_y) <= threshold:
            current.append(line)
            current_y = (current_y * (len(current) - 1) + line_y) / len(current)
            continue

        rows.append(current)
        current = [line]
        current_y = line_y

    if current:
        rows.append(current)

    return rows


def _make_candidate(value: float, mode: str, score: float, text: str, variant: str):
    return {
        'value': round(float(value), 1 if mode == 'trip' else 0),
        'input': _format_value(float(value), mode),
        'score': round(float(score), 4),
        'text': text,
        'variant': variant,
        'source': 'paddleocr',
    }


def _extract_trip_candidates(text: str, score: float, variant: str):
    folded = _fold_text(text)
    has_trip = 'TRIP' in folded
    has_km = 'KM' in folded
    digitized = re.sub(r'\s+', ' ', _digitize_text(text)).strip()
    candidates = []

    for match in re.finditer(r'(?<!\d)(\d{1,4}\.\d{1,2})(?!\d)', digitized):
        raw = match.group(1)
        if ':' in folded and not (has_trip or has_km):
            continue
        try:
            value = float(raw)
        except ValueError:
            continue
        if 0 < value <= 999.9:
            candidate_score = score + (0.35 if has_trip else 0) + (0.15 if has_km else 0) + 0.1
            candidates.append(_make_candidate(value, 'trip', candidate_score, text, variant))

    if has_trip or has_km:
        compact = re.sub(r'[^0-9]', ' ', digitized)
        for match in re.finditer(r'(?<!\d)(\d{3,4})(?!\d)', compact):
            digits = match.group(1)
            try:
                value = float(digits[:-1] + '.' + digits[-1])
            except ValueError:
                continue
            if 0 < value <= 999.9:
                candidate_score = score + (0.35 if has_trip else 0.2) + (0.15 if has_km else 0) + 0.05
                candidates.append(_make_candidate(value, 'trip', candidate_score, text, variant))

    return candidates


def _extract_odometer_candidates(text: str, score: float, variant: str):
    folded = _fold_text(text)
    has_odo = any(label in folded for label in ('ODO', 'ODOMETRO', 'ODOMETER'))
    has_km = 'KM' in folded
    digitized = re.sub(r'\s+', ' ', _digitize_text(text)).strip()
    candidates = []

    for match in re.finditer(r'(?<!\d)(\d{4,7})(?!\d)', re.sub(r'[^0-9]', ' ', digitized)):
        raw = match.group(1)
        try:
            value = float(raw)
        except ValueError:
            continue
        if 0 < value <= 9999999:
            candidate_score = score + (0.35 if has_odo else 0) + (0.1 if has_km else 0)
            candidates.append(_make_candidate(value, 'odometer', candidate_score, text, variant))

    return candidates


def _extract_candidates_from_text(text: str, mode: str, score: float, variant: str):
    if mode == 'odometer':
        return _extract_odometer_candidates(text, score, variant)
    return _extract_trip_candidates(text, score, variant)


def _pick_best_candidate(lines, mode: str, variant: str):
    candidates = []

    for line in lines:
        line_score = float(line.get('score') or 0)
        candidates.extend(_extract_candidates_from_text(line.get('text', ''), mode, line_score, variant))

    for row in _cluster_rows(lines):
        ordered_row = sorted(row, key=_line_center_x)
        row_text = ' '.join(item['text'] for item in ordered_row).strip()
        if not row_text:
            continue
        row_score = sum(float(item.get('score') or 0) for item in ordered_row) / max(1, len(ordered_row))
        candidates.extend(_extract_candidates_from_text(row_text, mode, row_score + 0.08, variant))

    if not candidates:
        return None

    def rank_key(candidate):
        value = float(candidate['value'])
        folded = _fold_text(candidate['text'])
        label_bonus = (
            ('TRIP' in folded) if mode == 'trip' else any(label in folded for label in ('ODO', 'ODOMETRO', 'ODOMETER'))
        )
        return (
            candidate['score'],
            1 if label_bonus else 0,
            1 if 'KM' in folded else 0,
            -abs(value - 120.0) if mode == 'trip' else -value,
        )

    return max(candidates, key=rank_key)


def _build_image_variants(image_bytes: bytes, mode: str):
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(image_bytes)) as source:
        image = ImageOps.exif_transpose(source).convert('RGB')
        width, height = image.size
        regions = [
            ('full', image),
        ]

        if mode == 'trip':
            regions.extend([
                ('top_panel', image.crop((0, int(height * 0.02), width, int(height * 0.60)))),
                ('trip_focus', image.crop((int(width * 0.12), int(height * 0.04), int(width * 0.88), int(height * 0.42)))),
            ])
        else:
            regions.extend([
                ('top_panel', image.crop((0, int(height * 0.02), width, int(height * 0.70)))),
                ('center_panel', image.crop((int(width * 0.08), int(height * 0.05), int(width * 0.92), int(height * 0.50)))),
            ])

        variants = []
        for region_name, region in regions:
            gray = ImageOps.grayscale(region)
            auto = ImageOps.autocontrast(gray)
            binary = auto.point(lambda pixel: 255 if pixel > 160 else 0, mode='L')
            inverted = ImageOps.invert(auto)

            variants.extend([
                {'name': f'{region_name}:rgb', 'image': region},
                {'name': f'{region_name}:gray', 'image': gray},
                {'name': f'{region_name}:auto', 'image': auto},
                {'name': f'{region_name}:binary', 'image': binary},
                {'name': f'{region_name}:invert', 'image': inverted},
            ])

        return variants


def _call_reader(reader, image_path: str):
    if hasattr(reader, 'predict'):
        return reader.predict(input=image_path)
    return reader.ocr(image_path, cls=False)


def _get_paddle_reader():
    global _PADDLE_READER

    if str(os.environ.get('PADDLE_OCR_ENABLED', 'true')).strip().lower() in {'0', 'false', 'no', 'off'}:
        raise RuntimeError('PaddleOCR desabilitado por configuracao.')

    if _PADDLE_READER is not None:
        return _PADDLE_READER

    with _PADDLE_READER_LOCK:
        if _PADDLE_READER is not None:
            return _PADDLE_READER

        from paddleocr import PaddleOCR

        _PADDLE_READER = PaddleOCR(
            lang='en',
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )
        return _PADDLE_READER


def read_km_from_image_bytes(image_bytes: bytes, mode: str):
    if not image_bytes:
        return {'found': False, 'candidate': None, 'text': '', 'lines': []}

    reader = _get_paddle_reader()
    best_candidate = None
    best_texts: list[str] = []
    raw_lines: list[dict] = []
    temp_paths: list[str] = []

    try:
        for variant in _build_image_variants(image_bytes, mode):
            handle = tempfile.NamedTemporaryFile(suffix='.png', delete=False)
            handle.close()
            variant['image'].save(handle.name, format='PNG', optimize=True)
            temp_paths.append(handle.name)

            lines = _extract_lines_from_prediction(_call_reader(reader, handle.name))
            raw_lines.extend(lines)
            if lines:
                best_texts.extend(line['text'] for line in lines if line.get('text'))

            candidate = _pick_best_candidate(lines, mode, variant['name'])
            if candidate and (best_candidate is None or candidate['score'] > best_candidate['score']):
                best_candidate = candidate
    finally:
        for path in temp_paths:
            try:
                os.remove(path)
            except OSError:
                pass

    joined_text = ' '.join(best_texts).strip()
    return {
        'found': bool(best_candidate),
        'candidate': best_candidate,
        'text': joined_text,
        'lines': raw_lines,
    }


@ocr_bp.route('/km', methods=['POST'])
@jwt_required
def read_km():
    image = request.files.get('photo')
    mode = _normalize_mode(request.form.get('mode'))

    if image is None or not image.filename:
        return jsonify({'error': 'Envie uma foto no campo "photo".'}), 400

    if request.content_length and request.content_length > _MAX_UPLOAD_BYTES:
        return jsonify({'error': 'A foto excede o limite permitido.'}), 413

    image_bytes = image.read()
    if not image_bytes:
        return jsonify({'error': 'Nao foi possivel ler a foto enviada.'}), 400

    if len(image_bytes) > _MAX_UPLOAD_BYTES:
        return jsonify({'error': 'A foto excede o limite permitido.'}), 413

    is_supported, image_error = _is_supported_image_upload(image, image_bytes)
    if not is_supported:
        return jsonify({'error': image_error}), 400

    try:
        result = read_km_from_image_bytes(image_bytes, mode)
    except ImportError as exc:
        current_app.logger.warning('OCR indisponivel por dependencia ausente: %s', exc)
        return jsonify({'error': _GENERIC_OCR_UNAVAILABLE_ERROR}), 503
    except RuntimeError as exc:
        current_app.logger.warning('OCR indisponivel por configuracao/servico: %s', exc)
        return jsonify({'error': _GENERIC_OCR_UNAVAILABLE_ERROR}), 503
    except Exception:
        current_app.logger.exception('Falha interna ao processar OCR')
        return jsonify({'error': _GENERIC_OCR_INTERNAL_ERROR}), 500

    return jsonify({
        'found': result['found'],
        'candidate': result['candidate'],
        'text': result['text'],
    })
