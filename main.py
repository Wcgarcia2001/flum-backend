# backend/main.py
from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
import pandas as pd
import io
import warnings
from typing import Dict, Any

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")

app = FastAPI(title="FLUM Processor API")

# Permitir CORS para Vercel (frontend)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # En producción, restringe a tu dominio de Vercel
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def concatenar_hojas_flum_from_bytes(file_bytes: bytes):
    # Leer hojas
    excel_file = pd.ExcelFile(io.BytesIO(file_bytes), engine='openpyxl')
    sheet_names = excel_file.sheet_names
    hojas_flum = [s for s in sheet_names if str(s).upper().startswith('FLUM')]
    
    if not hojas_flum:
        raise ValueError("No se encontraron hojas que comiencen con 'FLUM'.")

    dfs = []
    for hoja in hojas_flum:
        df = pd.read_excel(
            io.BytesIO(file_bytes),
            sheet_name=hoja,
            engine='openpyxl',
            dtype=str,
            na_filter=False
        )
        dfs.append(df)
    
    df_final = pd.concat(dfs, ignore_index=True)
    df_final.columns = df_final.columns.str.strip()
    return df_final

@app.post("/process-flum")
async def process_flum(file: UploadFile = File(...)):
    if not file.filename.endswith(('.xlsx')):
        raise HTTPException(status_code=400, detail="Solo se aceptan archivos .xlsx")

    try:
        contents = await file.read()
        df_raw = concatenar_hojas_flum_from_bytes(contents)

        # Guardar IDs originales
        ids_originales = set(df_raw["ID del SLC"].dropna().astype(str))

        # Copia para limpieza
        df = df_raw.copy()

        # Convertir fecha
        df['Actualizado'] = pd.to_datetime(df['Actualizado'], errors='coerce')
        df = df.dropna(subset=['Actualizado'])

        # Año y semana
        df['Año'] = df['Actualizado'].dt.year
        df['SemanaISO'] = df['Actualizado'].dt.isocalendar().week
        df['SemanaEtiqueta'] = df['Año'].astype(str) + "-S" + df['SemanaISO'].astype(str).str.zfill(2)
        df['OrdenAnimacion'] = df['Año'] * 100 + df['SemanaISO']
        df = df.sort_values('OrdenAnimacion').reset_index(drop=True)

        # Limpiar numéricos
        for col in ['Watts', 'Latitud', 'Longitud']:
            df[col] = pd.to_numeric(df[col], errors='coerce')
        df = df.dropna(subset=['Latitud', 'Longitud', 'Watts'])
        df['Watts'] = df['Watts'].clip(lower=0.001).round(3)

        ids_validos = set(df["ID del SLC"].dropna().astype(str))
        ids_no_validos = ids_originales - ids_validos

        # Conteo por semana (IDs únicos)
        contador_semanal_unicas = df.groupby('SemanaEtiqueta')["ID del SLC"].nunique().to_dict()

        # Preparar datos para el frontend
        records = df[[
            'ID del SLC', 'Latitud', 'Longitud', 'Watts',
            'AnguloFP', 'Nombre del SLC', 'SemanaEtiqueta'
        ]].to_dict(orient='records')

        return {
            "success": True,
            "total_registros": len(records),
            "luminarias_unicas": len(ids_validos),
            "ids_descartados": len(ids_no_validos),
            "semanas": contador_semanal_unicas,
            "data": records
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al procesar: {str(e)}")