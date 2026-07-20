import os
import tempfile
import math
from pathlib import Path
from PIL import Image
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm

def generate_mosaic_pdf(folder_path, item_w_mm, item_h_mm, output_path, include_back_page=True):
    page_w, page_h = A4
    margin = 5 * mm
    usable_w = page_w - (2 * margin)
    usable_h = page_h - (2 * margin)
    
    item_w_pt = item_w_mm * mm
    item_h_pt = item_h_mm * mm
    
    max_cols = int(usable_w // item_w_pt)
    max_rows = int(usable_h // item_h_pt)
    
    if max_cols == 0 or max_rows == 0:
        raise ValueError("O tamanho da imagem é maior que a área útil da folha A4.")
        
    max_per_page = max_cols * max_rows
    
    valid_exts = {'.jpg', '.jpeg', '.png', '.bmp'}
    images = [p for p in Path(folder_path).iterdir() if p.suffix.lower() in valid_exts]
    
    if not images:
        raise FileNotFoundError("Nenhuma imagem válida encontrada na pasta selecionada.")
        
    c = canvas.Canvas(str(output_path), pagesize=A4)
    
    # Lista para armazenar o layout de cada página para gerar o verso depois
    pages_history = []

    def get_best_grid(n, max_c, max_r):
        best_c, best_r = max_c, max_r
        min_score = float('inf')
        for col_count in range(1, max_c + 1):
            row_count = math.ceil(n / col_count)
            if row_count <= max_r:
                cuts = col_count + row_count
                empty_slots = (col_count * row_count) - n
                score = (cuts * 1000) + (empty_slots * 10) + abs(col_count - row_count)
                if score < min_score:
                    min_score = score
                    best_c, best_r = col_count, row_count
        return best_c, best_r

    def draw_crop_marks(canvas_obj, cols, rows, start_x, start_y, block_w, block_h):
        canvas_obj.setLineWidth(0.1)
        canvas_obj.setStrokeColorRGB(0, 0, 0)
        for i in range(cols + 1):
            x = start_x + (i * item_w_pt)
            canvas_obj.line(x, start_y - (2 * mm), x, start_y - (5 * mm))
            canvas_obj.line(x, start_y + block_h + (2 * mm), x, start_y + block_h + (5 * mm))
        for j in range(rows + 1):
            y = start_y + (j * item_h_pt)
            canvas_obj.line(start_x - (2 * mm), y, start_x - (5 * mm), y)
            canvas_obj.line(start_x + block_w + (2 * mm), y, start_x + block_w + (5 * mm), y)

    # --- FASE 1: GERAÇÃO DAS FRENTES (FOTOS) ---
    for i in range(0, len(images), max_per_page):
        batch = images[i:i + max_per_page]
        grid_cols, grid_rows = get_best_grid(len(batch), max_cols, max_rows)
        
        block_w = grid_cols * item_w_pt
        block_h = grid_rows * item_h_pt
        start_x = (page_w - block_w) / 2.0
        start_y = (page_h - block_h) / 2.0
        
        if include_back_page:
            pages_history.append({
                'batch': batch,
                'cols': grid_cols,
                'rows': grid_rows,
                'start_x': start_x,
                'start_y': start_y,
                'block_w': block_w,
                'block_h': block_h
            })
        
        draw_crop_marks(c, grid_cols, grid_rows, start_x, start_y, block_w, block_h)
        
        img_idx = 0
        for row in range(grid_rows):
            for col in range(grid_cols):
                if img_idx >= len(batch): break
                
                img_path = batch[img_idx]
                with Image.open(img_path) as img:
                    if img.mode in ('RGBA', 'P', 'CMYK'): img = img.convert('RGB')
                    target_w_px = int((item_w_mm / 25.4) * 300)
                    target_h_px = int((item_h_mm / 25.4) * 300)
                    img_resized = img.resize((target_w_px, target_h_px), Image.Resampling.LANCZOS)
                    temp_img = tempfile.NamedTemporaryFile(delete=False, suffix='.jpg')
                    img_resized.save(temp_img.name, format='JPEG', quality=95)
                
                x_pos = start_x + (col * item_w_pt)
                y_pos = start_y + block_h - ((row + 1) * item_h_pt)
                c.drawImage(temp_img.name, x_pos, y_pos, width=item_w_pt, height=item_h_pt)
                
                temp_img.close()
                os.unlink(temp_img.name)
                img_idx += 1
        c.showPage()

    if include_back_page:
        # --- FASE 2: GERAÇÃO DOS VERSOS (NOMES ESPELHADOS) ---
        for page in pages_history:
            batch = page['batch']
            cols = page['cols']
            rows = page['rows']
            start_x = page['start_x']
            start_y = page['start_y']
            block_w = page['block_w']
            block_h = page['block_h']

            draw_crop_marks(c, cols, rows, start_x, start_y, block_w, block_h)
            
            c.setFont("Helvetica", 8)
            
            img_idx = 0
            for row in range(rows):
                for col in range(cols):
                    if img_idx >= len(batch): break
                    
                    # NOME DO ARQUIVO (sem extensão)
                    file_name = batch[img_idx].stem
                    
                    # ESPELHAMENTO: Se na frente era coluna 'col', no verso é 'cols - 1 - col'
                    mirrored_col = cols - 1 - col
                    
                    x_pos_center = start_x + (mirrored_col * item_w_pt) + (item_w_pt / 2.0)
                    y_pos_center = start_y + block_h - ((row + 1) * item_h_pt) + (item_h_pt / 2.0) - 4
                    
                    c.drawCentredString(x_pos_center, y_pos_center, file_name)
                    img_idx += 1
            c.showPage()
        
    c.save()
