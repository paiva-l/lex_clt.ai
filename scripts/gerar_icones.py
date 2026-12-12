"""Gera os ícones da Lexo.AI (favicon, ícones do celular) em src/integracao/web/marca/.

Desenho: fundo marrom da lateral (#1E1513), um "L" grande (#F4EADD) e o "exo" menor (#E7C9A0, fonte Inter do
site) logo depois da haste, um pouco acima da perna do L. A imagem de compartilhamento (og.png) não é gerada aqui.

    python scripts/gerar_icones.py
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(__file__).resolve().parents[1]
MARCA = RAIZ / 'src/integracao/web/marca'
INTER = RAIZ / 'src/integracao/web/fontes/inter-latin-a5c409e2.woff2'
FUNDO, CLARO, CARAMELO = '#1E1513', '#F4EADD', '#E7C9A0'
LADO = 1024          # desenha grande e reduz, para as bordas ficarem lisas


def desenhar(arredondado: bool) -> Image.Image:
    img = Image.new('RGBA', (LADO, LADO), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    u = LADO / 512
    if arredondado:
        d.rounded_rectangle((0, 0, LADO - 1, LADO - 1), radius=int(112 * u), fill=FUNDO)
    else:
        d.rectangle((0, 0, LADO, LADO), fill=FUNDO)
    # o L, na fonte Inter (peso 600), e o "exo" logo à direita da haste, um pouco acima da perna do L
    def inter(tamanho, peso):
        f = ImageFont.truetype(str(INTER), int(tamanho))
        f.set_variation_by_axes([peso])
        return f
    letra_l, exo = inter(470 * u, 600), inter(150 * u, 500)
    lx0, ly0, lx1, ly1 = letra_l.getbbox('L')
    ex0, ey0, ex1, ey1 = exo.getbbox('exo')
    # espessura da haste e da perna, medida no próprio desenho da letra
    mascara = letra_l.getmask('L')
    meio = mascara.size[1] // 2
    cheios = [x for x in range(mascara.size[0]) if mascara.getpixel((x, meio)) > 127]
    recuo, haste = cheios[0], len(cheios)       # onde a haste começa dentro da letra e a sua espessura
    folga, subida = 14 * u, 34 * u            # espaço depois da haste; quanto o "exo" fica acima da perna
    largura = max(haste + folga + (ex1 - ex0), lx1 - lx0 - recuo)    # da haste até o fim do "exo" (ou da perna)
    x = (LADO - largura) / 2 - recuo                                  # x: início da caixa da letra
    y = (LADO - (ly1 - ly0)) / 2
    d.text((x - lx0, y - ly0), 'L', font=letra_l, fill=CLARO)
    topo_da_perna = y + (ly1 - ly0) - haste
    d.text((x + recuo + haste + folga - ex0, topo_da_perna - subida - ey1), 'exo', font=exo, fill=CARAMELO)
    return img


def main():
    redondo, quadrado = desenhar(True), desenhar(False)
    reduzir = lambda img, n: img.resize((n, n), Image.LANCZOS)
    reduzir(redondo, 512).save(MARCA / 'icone-512.png', optimize=True)
    reduzir(redondo, 192).save(MARCA / 'icone-192.png', optimize=True)
    reduzir(redondo, 32).save(MARCA / 'icone-32.png', optimize=True)
    reduzir(quadrado, 180).convert('RGB').save(MARCA / 'apple-touch-icon.png', optimize=True)   # o iPhone arredonda
    reduzir(redondo, 256).save(MARCA / 'favicon.ico', sizes=[(16, 16), (32, 32), (48, 48)])
    print('ícones gerados em', MARCA.relative_to(RAIZ))


if __name__ == '__main__':
    main()
