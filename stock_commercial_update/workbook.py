"""Parse the four current workbooks and derive the commercial classification."""
from collections import Counter
import datetime
from io import BytesIO
from itertools import zip_longest
import math
import re
import unicodedata
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.cell import WriteOnlyCell

from .rpc import Issue

FILES = {'stock': 'Stock completo', 'measures': 'Sets y rollos',
         'page': 'SKU Page', 'scraped': 'Scraped'}
FACTORS = {'(10 METER ROLL)': (1, 10), '(5 METER ROLL)': (1, 5),
           '10PCS/SET': (10, 1), '6PCS/SET': (6, 1)}


def norm(value):
    text = unicodedata.normalize('NFKD', str(value or '')).casefold()
    return ''.join(c for c in text if c.isalnum())


def sku(value):
    if value is None or value is False:
        return ''
    text = str(value).strip()
    if text.lower() in ('nan', 'none'):
        return ''
    return re.sub(r'^([0-9]+)\.0$', r'\1', text)


def number(value, where):
    if value is None or str(value).strip() in ('', '-', '—'):
        return 0
    try:
        n = float(str(value).strip().replace(',', '.'))
        if not math.isfinite(n):
            raise ValueError
        return int(n)
    except (ValueError, OverflowError):
        raise Issue(f'{where}. Cantidad no válida.') from None


def read_rows(raw, kind, titles, sheet_name=None, header=1):
    label = FILES[kind]
    book = None
    try:
        if not raw:
            raise Issue(f'Falta el documento {label}.')
        with ZipFile(BytesIO(raw)) as z:
            if len(z.infolist()) > 3000 or sum(f.file_size for f in z.infolist()) > 180 * 1024**2:
                raise Issue(f'{label}. Libro demasiado grande para procesarlo.')
        book = load_workbook(BytesIO(raw), read_only=True, data_only=True, keep_links=False)
        if sheet_name and sheet_name not in book.sheetnames:
            raise Issue(f'{label}. Falta la hoja {sheet_name}.')
        sheet = book[sheet_name] if sheet_name else book.worksheets[0]
        if (sheet.max_column or 0) > 1024 or (sheet.max_row or 0) > 250000:
            raise Issue(f'{label}. Revise las dimensiones de la hoja {sheet.title}.')
        reader = sheet.iter_rows(min_row=header)
        names = [norm(c.value) for c in next(reader, ())]
        indexes = []
        for title in titles:
            alternatives = {norm(v) for v in title.split('|')}
            candidates = [i for i, h in enumerate(names) if h in alternatives]
            if len(candidates) != 1:
                raise Issue(f'{label} · {sheet.title}, fila {header}. Falta o se repite la columna {title}.')
            indexes.append(candidates[0])
        found = False
        for line, row in enumerate(reader, header + 1):
            cells = [row[i] if i < len(row) else None for i in indexes]
            if any(c is not None and c.data_type == 'e' for c in cells):
                raise Issue(f'{label}, fila {line}. Hay un error de Excel en una columna utilizada.')
            values = [c.value if c is not None else None for c in cells]
            code = sku(values[0])
            if not code:
                continue
            found = True
            yield line, code, values[1:]
        if not found:
            raise Issue(f'{label}. No hay referencias en la hoja {sheet.title}.')
    except Issue:
        raise
    except Exception as exc:
        raise Issue(f'{label}. No se pudo leer el XLSX ({type(exc).__name__}).') from None
    finally:
        if book is not None:
            book.close()


def parse(files):
    units, stock = {}, {}
    for line, code, (unit,) in read_rows(files['measures'], 'measures', ['SKU', 'MEDIDA']):
        unit = str(unit or '').strip().upper()
        if code in units and units[code] != unit:
            raise Issue(f'Sets y rollos, fila {line}. Medidas distintas para {code}.')
        units[code] = unit
    numeric_data = False
    for line, code, (es, bg, eta) in read_rows(files['stock'], 'stock',
            ['SKU', 'Stock ES', 'Stock BG', 'Próx. Llegada BG'], header=3):
        factor, divisor = FACTORS.get(units.get(code), (1, 1))
        numeric_data |= any(v is not None and str(v).strip() not in ('', '-', '—') for v in (es, bg))
        madrid = int(number(es, f'Stock ES, fila {line}') * factor / divisor)
        bulgaria = max(0, int(number(bg, f'Stock BG, fila {line}') * factor / divisor))
        if isinstance(eta, (datetime.date, datetime.time)):
            eta = eta.isoformat()
        eta = str(eta or '').strip()
        if eta.casefold() in ('nan', 'nat', '-', '—'):
            eta = ''
        values = (madrid, bulgaria, eta)
        if code in stock and stock[code] != values:
            raise Issue(f'Stock completo, fila {line}. Cantidades o llegadas distintas para {code}.')
        stock[code] = values
    if not numeric_data:
        raise Issue('No se han leído cantidades. Revise las fórmulas y guarde el libro recalculado.')
    vs = dict.fromkeys(code for _, code, _ in read_rows(files['page'], 'page', ['SKU']))
    vd, vn = {}, {}
    for _, code, (category,) in read_rows(files['scraped'], 'scraped', ['SKU|default_code', 'Categoría|category'], 'ES'):
        if norm(category) == 'descatalogados':
            vd[code] = None
        elif norm(category) == 'nuevosproductos':
            vn[code] = None
    if not vd and not vn:
        raise Issue('Scraped · ES. No se encontraron las categorías Descatalogados o Nuevos Productos.')
    return dict(stock=stock, VS=list(vs), VD=list(vd), VN=list(vn))


def classify(data, local):
    stock = data['stock']
    vs, vd = set(data['VS']), set(data['VD'])
    cols = {'VS': [s for s in data['VS'] if s not in vd],
            'VN': [s for s in data['VN'] if s not in vs], 'VD': [], 'VZ': []}
    for code in data['VD']:
        es, bg, eta = stock.get(code, (0, 0, ''))
        empty = code in local and local[code] < 1 and es <= 0 and bg < 1 and not eta
        cols['VZ' if empty else 'VD'].append(code)
    counts = Counter(code for codes in cols.values() for code in codes)
    prefixes = {code: prefix for prefix, codes in cols.items() for code in codes if counts[code] == 1}
    conflicts = sorted(code for code, count in counts.items() if count > 1)
    upcoming = [code for code, (es, bg, eta) in stock.items()
                if eta and bg <= 0 and code in local and local[code] < 1]
    for prefix in ('VN', 'VS', 'VD', 'VZ'):
        cols['Novedades ' + prefix] = [code for code in cols[prefix] if code not in local]
    return dict(stock=stock, local=local, columns=cols, prefixes=prefixes,
                conflicts=conflicts, upcoming=set(upcoming))


def report(data, result):
    wb = Workbook(write_only=True)
    def tab(name, headings, rows):
        ws = wb.create_sheet(name)
        ws.freeze_panes = 'A2'
        ws.append(headings)
        for row in rows:
            cells = []
            for value in row:
                if isinstance(value, str):
                    cell = WriteOnlyCell(ws, value=value)
                    cell.data_type = 's'
                    value = cell
                cells.append(value)
            ws.append(cells)
    stock = data['stock']
    tab('Madrid', ['SKU', 'STOCK'], ((s, v[0]) for s, v in stock.items()))
    tab('Bulgaria', ['SKU', 'STOCK', 'Próx. Llegada BG'], ((s, v[1], v[2]) for s, v in stock.items()))
    tab('VS', ['SKU'], ((s,) for s in data['VS']))
    tab('Odoo', ['SKU', 'STOCK'], sorted(result['local'].items()))
    for name in ('VD', 'VN'):
        tab(name, ['SKU'], ((s,) for s in data[name]))
    cols = result['columns']
    tab('Resultado', list(cols), zip_longest(*cols.values()))
    tab('Proximamente', ['SKU'], ((s,) for s in sorted(result['upcoming'])))
    output = BytesIO()
    wb.save(output)
    return output.getvalue()
