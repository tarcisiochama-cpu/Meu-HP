"""
Arquivo: dashboard/urls.py
Descrição: Arquitetura de rotas multipáginas do Observatório de Sinistros (PRF).
"""

from django.urls import path
from . import views

app_name = 'dashboard'

urlpatterns = [
    # Rota 1: Visão Geral Executiva
    path('', views.index, name='index'),
    
    # Rota 2: Análise de Rodovias e Trechos Críticos
    path('rodovias/', views.rodovias, name='rodovias'),
    
    # Rota 3: Fator Humano e Dinâmica dos Sinistros
    path('causas/', views.causas, name='causas'),
    
    # Rota 4: Inteligência Temporal e Clima
    path('temporal/', views.temporal, name='temporal'),
]
