package bot

import (
	"bytes"
	"context"
	"errors"
	"image"
	"image/color"
	"image/draw"
	"image/jpeg"
	"image/png"
	"math"
	"os"
	"sync"
)

const side = 420

func cropPortrait(src []byte) ([]byte, error) {
	cfg, err := jpeg.DecodeConfig(bytes.NewReader(src))
	if err != nil || cfg.Width <= 0 || cfg.Height <= 0 || cfg.Width > 4096 || cfg.Height > 4096 {
		return nil, errors.New("invalid portrait")
	}
	im, err := jpeg.Decode(bytes.NewReader(src))
	if err != nil {
		return nil, err
	}
	size := min(cfg.Width, cfg.Height)
	out := image.NewRGBA(image.Rect(0, 0, side, side))
	for y := range side {
		for x := range side {
			out.Set(x, y, im.At((cfg.Width-size)/2+x*size/side, (cfg.Height-size)/2+y*size/side))
		}
	}
	return jpg(out)
}
func jpg(im image.Image) ([]byte, error) {
	var buf bytes.Buffer
	err := jpeg.Encode(&buf, im, &jpeg.Options{Quality: 92})
	return buf.Bytes(), err
}

var cardBackground = sync.OnceValues(func() (image.Image, error) {
	f, err := os.Open(rootFile("media/card.png"))
	if err != nil {
		return nil, err
	}
	defer f.Close()
	return png.Decode(f)
})

func portraitEdge(x, y float64, shape string) float64 {
	x, y = math.Abs(x), math.Abs(y)
	switch shape {
	case "square":
		return math.Hypot(max(0, x-148), max(0, y-148)) - 52
	case "hex":
		return max(x, .5*x+math.Sqrt(3)*.5*y) - 178
	default:
		return math.Hypot(x, y) - 200
	}
}

func renderCard(photo []byte, shape string) ([]byte, error) {
	im, err := jpeg.Decode(bytes.NewReader(photo))
	if err != nil {
		return nil, err
	}
	bg, err := cardBackground()
	if err != nil {
		return nil, err
	}
	out := image.NewRGBA(bg.Bounds())
	draw.Draw(out, out.Bounds(), bg, image.Point{}, draw.Src)
	for y := -250; y <= 250; y++ {
		for x := -250; x <= 250; x++ {
			dist := portraitEdge(float64(x), float64(y), shape)
			if dist > 46 {
				continue
			}
			px, py := 305+x, 400+y
			if dist < 0 {
				out.Set(px, py, im.At(x+side/2, y+side/2))
				continue
			}
			c := out.RGBAAt(px, py)
			glow := math.Exp(-dist / 13)
			if dist >= 4 && dist < 9 || dist >= 17 && dist < 18 {
				glow = 1
			}
			blend := func(v, target uint8) uint8 { return uint8(float64(v)*(1-glow) + float64(target)*glow) }
			out.SetRGBA(px, py, color.RGBA{blend(c.R, 168), blend(c.G, 255), blend(c.B, 155), 255})
		}
	}
	return jpg(out)
}
func (e *Engine) cardPhoto(ctx context.Context, id int64) ([]byte, error) {
	var photo []byte
	var shape string
	err := e.db.QueryRowContext(ctx, `SELECT portrait,shape FROM EmojiProfiles WHERE user_id=? AND portrait IS NOT NULL AND EXISTS(SELECT 1 FROM EmojiPayments WHERE user_id=? AND product='avatar' AND refunded=0)`, id, id).Scan(&photo, &shape)
	if err != nil {
		return nil, err
	}
	return renderCard(photo, shape)
}
