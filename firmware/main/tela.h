// A tela por baixo do rosto: ligar o painel, a trava do LVGL e o brilho.
// Separada de rosto.c para o simulador do PC trocar so este arquivo.
#pragma once

void tela_iniciar(void);   // painel, toque e LVGL prontos; o LVGL ja comeca a rodar
void tela_travar(void);    // obrigatoria antes de qualquer lv_* fora da tarefa da tela
void tela_soltar(void);
void tela_brilho(int pct); // so de dentro da tarefa da tela
void tela_apagar(void);    // painel dormindo; so religando a placa ele volta
