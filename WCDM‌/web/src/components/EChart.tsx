import * as echarts from 'echarts'
import { useEffect, useRef } from 'react'

interface Props {
  option: Record<string, unknown>
  height?: number
}

/** ECharts 轻封装：负责 init / setOption / resize / dispose。 */
export default function EChart({ option, height = 320 }: Props) {
  const domRef = useRef<HTMLDivElement>(null)
  const chartRef = useRef<echarts.ECharts | null>(null)

  useEffect(() => {
    if (!domRef.current) return
    const chart = echarts.init(domRef.current)
    chartRef.current = chart
    const onResize = () => chart.resize()
    window.addEventListener('resize', onResize)
    return () => {
      window.removeEventListener('resize', onResize)
      chart.dispose()
      chartRef.current = null
    }
  }, [])

  useEffect(() => {
    chartRef.current?.setOption(option as echarts.EChartsOption, true)
  }, [option])

  return <div ref={domRef} style={{ width: '100%', height }} />
}
