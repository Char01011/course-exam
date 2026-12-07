import { useEffect, useRef } from 'react'

/** Layered carriers form a static illustration that scales with its container. */
export function SignalArt() {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const canvas = ref.current
    if (!canvas) return
    const draw = () => {
      const width = canvas.clientWidth
      const height = canvas.clientHeight
      const scale = Math.min(window.devicePixelRatio || 1, 2)
      canvas.width = Math.round(width * scale)
      canvas.height = Math.round(height * scale)
      const ctx = canvas.getContext('2d')
      if (!ctx) return
      ctx.scale(scale, scale)
      const ink = ctx.createLinearGradient(0, 0, width, height)
      ink.addColorStop(0, '#9381ff')
      ink.addColorStop(.52, '#c4b2ff')
      ink.addColorStop(1, '#5e8cff')
      ctx.strokeStyle = ink
      ctx.lineWidth = 1
      for (let row = 0; row < 65; row++) {
        const depth = row / 64
        ctx.beginPath()
        for (let x = 0; x <= width + 3; x += 3) {
          const u = x / width
          const wave = Math.sin(u * 7.2 + depth * 3.5)
          const y = height * (.55 + .26 * wave + .19 * depth + .10 * Math.sin(u * 10 - depth * 3))
          if (x === 0) ctx.moveTo(x, y)
          else ctx.lineTo(x, y)
        }
        ctx.globalAlpha = .32 + .45 * depth
        ctx.stroke()
      }
    }
    const observer = new ResizeObserver(draw)
    observer.observe(canvas)
    return () => observer.disconnect()
  }, [])
  return <canvas ref={ref} className="signal-art" aria-hidden="true"/>
}
