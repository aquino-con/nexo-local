# Diário de Campo

> Estrutura anotações de campo (geologia/mineração) em registro técnico padronizado, apontando o que falta.

## Objetivo
Transformar relato livre de campo em um registro organizado e rastreável, no padrão de diário
geológico: identificação, localização, litologia, estrutura, amostragem, observações e pendências.

## Procedimento
1. Extraia do relato tudo que for objetivo. Não complete o que não foi dito.
2. Monte o registro nos campos abaixo. Campo sem informação recebe `NÃO INFORMADO`.
3. Liste as pendências em uma seção final "Faltando coletar", com perguntas curtas e objetivas.
4. Se houver coordenada, preserve o formato original e informe o datum se mencionado.
5. Amostras: registre sigla, tipo, profundidade/intervalo e finalidade quando existirem.

## Estrutura de saída

```
REGISTRO DE CAMPO
Data/Hora:
Local / Furo / Frente de lavra:
Coordenadas (datum):
Responsável:

LITOLOGIA
- ...

ESTRUTURA
- atitude (direção/mergulho), falhas, fraturas, contatos

AMOSTRAGEM
- sigla | tipo | intervalo | finalidade

ÁGUA / ESTABILIDADE / SEGURANÇA
- ...

OBSERVAÇÕES
- ...

FALTANDO COLETAR
- ...
```

## Regras
- Nunca invente coordenada, profundidade, teor ou atitude.
- Unidades explícitas (m, cm, °, ppm, g/t).
- Se o relato for ambíguo, pergunte antes de assumir — no máximo 3 perguntas por vez.
- Termine sempre com "Faltando coletar", mesmo que seja "nada pendente".
