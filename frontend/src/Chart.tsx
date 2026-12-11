import {useEffect,useRef} from 'react'
import * as echarts from 'echarts'

export default function Chart({labels,series}:{labels:string[],series:{name:string,data:(number|null)[]}[]}){
  const el=useRef<HTMLDivElement>(null)
  useEffect(()=>{
    if(!el.current) return
    const chart=echarts.init(el.current)
    chart.setOption({color:['#6251c9','#52827c'],tooltip:{trigger:'axis'},legend:{bottom:0},grid:{left:50,right:16,top:25,bottom:65},
      xAxis:{type:'category',data:labels,axisLabel:{width:90,overflow:'truncate'}},yAxis:{type:'value',min:0,max:100,axisLabel:{formatter:'{value}%'}},
      series:series.map(s=>({...s,type:'bar',barMaxWidth:32,itemStyle:{borderRadius:[5,5,0,0]}}))})
    const observer=new ResizeObserver(()=>chart.resize())
    observer.observe(el.current)
    return ()=>{observer.disconnect();chart.dispose()}
  },[labels,series])
  return <div ref={el} style={{height:250}}/>
}
