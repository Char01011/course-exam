import React,{useState} from 'react'
import {Alert,Button,Card,Checkbox,Input,InputNumber,Radio,Select,Space,Tag} from 'antd'

export type Kind='short'|'single'|'multiple'|'boolean'
const labels:Record<Kind,string>={short:'简答题',single:'单选题',multiple:'多选题',boolean:'判断题'}
export type Q={explanation?:string,reference?:string,id:number,prompt:string,maximum:number,rate?:number|null,kind:Kind,options:string[],solution?:number[],image:number|null,note?:string,favorite?:boolean,messages:{student:string,author:string,body:string}[]}
export type Action=(path:string,data:unknown)=>Promise<boolean>
type FileRef={id:number,name:string}
type Draft={explanation?:string,reference?:string,key:number,kind:Kind,prompt:string,maximum:number,options:string[],solution:number[],image?:number|null,file?:File}
const draft=(key:number):Draft=>({key,kind:'short',prompt:'',maximum:10,options:['','','',''],solution:[]})
const optionsFor=(q:Draft)=>q.kind==='boolean'?['正确','错误']:q.options

async function upload(file:File):Promise<FileRef>{
  if(!file.size || file.size>8*1024*1024) throw Error('请选择非空文件，每个文件最大 8 MB。')
  const r=await fetch('/api/files?name='+encodeURIComponent(file.name),{method:'POST',body:file})
  if(!r.ok) throw Error((await r.json()).detail || '上传失败')
  return r.json()
}
function optionMark(kind:Kind,index:number):string {
  if(kind==='boolean') return index===0?'✅':'❌'
  const letter=String.fromCharCode(65+index%26)
  return index<26?letter:optionMark(kind,Math.floor(index/26)-1)+letter
}

function OptionLabel({kind,index,text}:{kind:Kind,index:number,text:string}){
  return <span className="option-content"><span className="option-mark">{optionMark(kind,index)}</span><span>{text}</span></span>
}

export function ReviewOptions({q}:{q:Q}){
  if(!q.options.length) return null
  return <ul className={'option-list '+(q.kind==='boolean'?'binary':'')}>{q.options.map((text,i)=>{
    const correct=q.solution?.includes(i)
    return <li key={i} className={correct?'keyed':''}><OptionLabel kind={q.kind} index={i} text={text}/>{correct&&<small>正确答案</small>}</li>
  })}</ul>
}

export function answerText(q:Q,body:string){
  if(q.kind==='short') return body
  const selections=q.kind==='multiple'?body.split('、'):[body]
  if(selections.some(s=>!q.options.includes(s))) return body
  return selections.map(s=>optionMark(q.kind,q.options.indexOf(s))+' '+s).join('　')
}

export function Choices({kind,options,value,onChange}:{kind:Kind,options:string[],value:number[],onChange:(v:number[])=>void}){
  const items=options.map((text,i)=>({label:<OptionLabel kind={kind} index={i} text={text}/>,value:i}))
  const cls='choice-controls '+(kind==='boolean'?'binary':'')
  return kind==='multiple'?<Checkbox.Group className={cls} options={items} value={value} onChange={v=>onChange(v as number[])}/>:
    <Radio.Group className={cls} options={items} value={value[0]} onChange={e=>onChange([e.target.value])}/>
}

export type TeacherDraft={after_review?:boolean,objective_only?:boolean,target_classes?:string[]|null,id:string,version:number,title:string,category:string,deadline:string|null,minutes:number|null,show_key:boolean,show_analysis:boolean,show_score:boolean,questions:Omit<Draft,'key'|'file'>[]}

export function Publish({act,saved,classes}:{classes:string[],act:Action,saved?:TeacherDraft}){
  const [title,setTitle]=useState(saved?.title??''),[rows,setRows]=useState<Draft[]>(()=>saved?.questions.map((q,key)=>({...q,key}))??[draft(0)])
  const [busy,setBusy]=useState(false),[error,setError]=useState('')
  const [deadline,setDeadline]=useState(()=>saved?.deadline?new Date(Date.parse(saved.deadline)+8*3600000).toISOString().slice(0,16):'')
  const [category,setCategory]=useState(saved?.category??'作业'),[minutes,setMinutes]=useState<number|null>(saved?.minutes??null)
  const [showKey,setKey]=useState(saved?.show_key??false),[showAnalysis,setAnalysis]=useState(saved?.show_analysis??false),[showScore,setScore]=useState(saved?.show_score??true)
  const [afterReview,setAfterReview]=useState(saved?.after_review??false),[showSubjective,setSubjective]=useState(!saved?.objective_only)
  const [targets,setTargets]=useState<string[]>(saved?.target_classes??[])
  const [draftId]=useState(()=>saved?.id??crypto.randomUUID())
  const next=React.useRef(rows.length)
  function update(key:number,patch:Partial<Draft>){setRows(old=>old.map(q=>q.key===key?{...q,...patch}:q))}
  async function publish(saveOnly=false){
    setBusy(true);setError('')
    try{
      if(!saveOnly&&!targets.length)throw Error('请至少选择一个投放班级。')
      const questions=[]
      for(const q of rows){
        const image=q.file?(await upload(q.file)).id:q.image??null
        questions.push({reference:q.reference,explanation:q.explanation,kind:q.kind,prompt:q.prompt,maximum:q.maximum,image,options:optionsFor(q),solution:q.solution})
      }
      const task={target_classes:targets,title,questions,category,minutes,after_review:afterReview,objective_only:!showSubjective,show_key:showKey,show_analysis:showAnalysis,show_score:showScore,deadline:deadline?deadline+':00+08:00':null}
      if(saveOnly){
        if(await act('/teacher-drafts/'+draftId,{version:saved?.version??0,task}))location.hash=''
      }else{
        await act('/tasks',{...task,draft_id:saved?.id,draft_version:saved?.version??0})
      }
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <Card className="composer"><form className="editor" onSubmit={e=>{e.preventDefault();publish()}}>
    <div className="assignment-settings"><label>任务名称<Input required value={title} onChange={e=>setTitle(e.target.value)}/></label>
    <label>截止时间（北京时间，可选）<Input type="datetime-local" value={deadline} onChange={e=>setDeadline(e.target.value)}/></label></div>
    <div className="assignment-settings"><label>任务类型<Select value={category} onChange={setCategory} options={['作业','考试'].map(value=>({value,label:value}))}/></label><label>作答时限（分钟）<InputNumber style={{width:'100%'}} min={1} max={10080} precision={0} value={minutes} placeholder="不限时" onChange={setMinutes}/></label></div>
    <label>投放班级<Select mode="multiple" aria-label="投放班级" placeholder="选择一个或多个班级" allowClear value={targets} onChange={setTargets}
      options={classes.map(value=>({value,label:value}))}/></label>
    <fieldset className="feedback-settings"><legend>学生反馈设置</legend><label>反馈公布时机<Select value={afterReview?"review":"submit"} onChange={v=>setAfterReview(v==="review")} options={[{value:"submit",label:"交卷后"},{value:"review",label:"整份答卷批阅完成后"}]}/></label><div className="feedback-grid">
      <label><input type="checkbox" checked={showKey} onChange={e=>setKey(e.target.checked)}/>参考答案</label>
      <label><input type="checkbox" checked={showAnalysis} onChange={e=>setAnalysis(e.target.checked)}/>逐题解析</label>
      <label><input type="checkbox" checked={showSubjective} onChange={e=>setSubjective(e.target.checked)}/>主观题得分</label>
      <label><input type="checkbox" checked={showScore} onChange={e=>setScore(e.target.checked)}/>客观题得分</label>
    </div></fieldset>
    {rows.map((q,i)=><fieldset key={q.key}><legend>第 {i+1} 题</legend>
      <Select aria-label="题型" value={q.kind} options={Object.entries(labels).map(([value,label])=>({value,label}))} onChange={kind=>update(q.key,{kind,solution:[]})}/>
      <label>题干<Input.TextArea rows={4} required={!q.file&&!q.image} value={q.prompt} placeholder="输入文字或上传题图" onChange={e=>update(q.key,{prompt:e.target.value})}/></label>
      {q.image&&!q.file&&<img className="draft-image" src={'/api/files/'+q.image} alt="草稿中保存的题图"/>}
      <label>题图（最大 8 MB）<input type="file" accept="image/png,image/jpeg,image/webp,image/gif" onChange={e=>update(q.key,{file:e.target.files?.[0]})}/></label>
      {['single','multiple'].includes(q.kind)&&<>{q.options.map((s,j)=><Input key={j} required prefix={<span className="option-mark">{optionMark(q.kind,j)}</span>} aria-label={'选项 '+optionMark(q.kind,j)} placeholder="输入选项内容" value={s} onChange={e=>update(q.key,{options:q.options.map((v,k)=>j===k?e.target.value:v)})}/>)}
        <Space wrap><Button onClick={()=>update(q.key,{options:[...q.options,'']})}>增加选项</Button>{q.options.length>2&&<Button onClick={()=>update(q.key,{options:q.options.slice(0,-1),solution:q.solution.filter(n=>n<q.options.length-1)})}>移除末项</Button>}</Space></>}
      {q.kind!=='short'&&<div>正确答案<Choices kind={q.kind} options={optionsFor(q)} value={q.solution} onChange={solution=>update(q.key,{solution})}/></div>}
      {showKey&&q.kind==='short'&&<label>参考答案<Input.TextArea required value={q.reference??''} onChange={e=>update(q.key,{reference:e.target.value})}/></label>}
      {showAnalysis&&<label>题目解析<Input.TextArea required rows={3} value={q.explanation??''} onChange={e=>update(q.key,{explanation:e.target.value})}/></label>}
      <label>分值 <InputNumber min={1} max={1000} precision={0} value={q.maximum} onChange={v=>update(q.key,{maximum:v??0})}/></label>
      {rows.length>1&&<Button onClick={()=>setRows(rows.filter(r=>r.key!==q.key))}>移除此题</Button>}
    </fieldset>)}
    {error&&<Alert type="error" message={error}/>}
    <Space wrap><Button onClick={()=>setRows([...rows,draft(next.current++)])}>添加题目</Button><Button htmlType="button" disabled={busy} onClick={()=>publish(true)}>保存草稿</Button><Button type="primary" htmlType="submit" loading={busy}>发布{category}</Button></Space>
  </form></Card>
}

export function Prompt({q,i}:{q:Q,i:number}){
  return <div className="prompt"><Tag>{labels[q.kind]}</Tag><b>第 {i+1} 题</b> · {q.maximum} 分
    {q.prompt&&<p>{q.prompt}</p>}{q.image&&<img src={'/api/files/'+q.image} alt={'第 '+(i+1)+' 题题图'}/>}</div>
}

function Thread({q,student,act}:{q:Q,student?:string,act:Action}){
  const [body,setBody]=useState(''),[sending,setSending]=useState(false)
  const messages=q.messages.filter(m=>!student||m.student===student)
  async function send(){
    setSending(true)
    try{if(await act('/questions/'+q.id+'/messages',{body,student}))setBody('')}finally{setSending(false)}
  }
  return <div className="thread">{messages.map((m,i)=><p key={i}><b>{m.author==='teacher'?'教师':'学生'}</b>　{m.body}</p>)}
    <Input.TextArea value={body} maxLength={5000} placeholder={student?'回复这位学生':'写下你对这道题的疑问'} onChange={e=>setBody(e.target.value)}/>
    <Button disabled={!body.trim()} loading={sending} onClick={send}>{student?'发送回复':'向老师提问'}</Button></div>
}

function ToolIcon({kind,filled=false}:{kind:'bookmark'|'note'|'chat',filled?:boolean}){
  const paths={bookmark:'M6 4h12v16l-6-4-6 4z',note:'M6 3h9l4 4v14H6z M9 11h7 M9 15h5',chat:'M4 4h16v12H9l-5 4z M8 9h8'}
  return <svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true" fill={filled?'currentColor':'none'} stroke="currentColor" strokeWidth="1.7" strokeLinejoin="round" strokeLinecap="round"><path d={paths[kind]}/></svg>
}

export function StudyTools({q,act}:{q:Q,act:Action}){
  const [note,setNote]=useState(q.note??'')
  const [panel,setPanel]=useState<'note'|'chat'|null>(null)
  const [saving,setSaving]=useState(false),[collecting,setCollecting]=useState(false)
  const id=React.useId()
  async function toggleFavorite(){
    setCollecting(true)
    try{await act('/questions/'+q.id+'/study',{favorite:!q.favorite})}finally{setCollecting(false)}
  }
  async function saveNote(){
    setSaving(true)
    try{await act('/questions/'+q.id+'/study',{note})}finally{setSaving(false)}
  }
  return <div className="question-tools">
    <div className="tool-strip" role="group" aria-label="本题学习工具">
      <button type="button" className="collect-tool" aria-pressed={!!q.favorite} disabled={collecting} title={q.favorite?'点击移出错题本':'将本题收入错题本'} onClick={toggleFavorite}>
        <ToolIcon kind="bookmark" filled={q.favorite}/>{q.favorite?'已加入错题本':'加入错题本'}
      </button>
      <button type="button" aria-expanded={panel==='note'} aria-controls={id+'-note'} onClick={()=>setPanel(panel==='note'?null:'note')}><ToolIcon kind="note"/>个人笔记</button>
      <button type="button" aria-expanded={panel==='chat'} aria-controls={id+'-chat'} onClick={()=>setPanel(panel==='chat'?null:'chat')}><ToolIcon kind="chat"/>本题答疑{q.messages.length>0&&<span className="message-count" aria-label={q.messages.length+' 条消息'}>{q.messages.length}</span>}</button>
    </div>
    <div id={id+'-note'} hidden={panel!=='note'} className="tool-panel">
      <label htmlFor={id+'-input'}>个人笔记 <small>仅自己可见</small></label>
      <Input.TextArea id={id+'-input'} rows={3} maxLength={10000} value={note} placeholder="记下解题思路或易错点" onChange={e=>setNote(e.target.value)}/>
      <Button disabled={note===(q.note??'')} loading={saving} onClick={saveNote}>保存笔记</Button>
    </div>
    <div id={id+'-chat'} hidden={panel!=='chat'} className="tool-panel"><Thread q={q} act={act}/></div>
  </div>
}

export function Discussion({questions,students,act}:{questions:Q[],students:Record<string,string>,act:Action}){
  const [student,choose]=useState(Object.keys(students).find(s=>questions.some(q=>q.messages.some(m=>m.student===s)))??Object.keys(students)[0])
  const firstThread=questions.find(q=>q.messages.some(m=>m.student===student))?.id
  return <Card title="本次任务答疑区"><Select aria-label="选择答疑学生" style={{width:'100%'}} value={student} onChange={choose} options={Object.entries(students).map(([value,name])=>({value,label:name+' · '+questions.reduce((n,q)=>n+q.messages.filter(m=>m.student===value).length,0)+' 条消息'}))}/>
    {student&&questions.map((q,i)=><details className="discussion-question" key={student+':'+q.id} open={q.id===firstThread}><summary>第 {i+1} 题 · {q.prompt||'图片题'}（{q.messages.filter(m=>m.student===student).length} 条消息）</summary>
      <div className="discussion-columns">
        <section aria-label="题目详情"><Prompt q={q} i={i}/><ReviewOptions q={q}/>
          {q.reference&&<p><strong>参考答案</strong>　{q.reference}</p>}
          {q.explanation&&<p><strong>解析</strong>　{q.explanation}</p>}
        </section>
        <section aria-label="答疑记录"><h3>与{students[student]}的答疑记录</h3>
          <Thread q={q} student={student} act={act}/>
        </section>
      </div></details>)}</Card>
}

export type Attempt={saved_at?:string|null,started:string,expires:string|null,draft:Record<number,{body?:string,choices?:number[],files?:number[]}>}
type ResponseDraft={stored?:number[],body?:string,choices?:number[],files?:File[]}
export function AnswerSheet({id,questions,act,attempt}:{attempt:Attempt,id:number,questions:Q[],act:Action}){
  const [values,setValues]=useState<Record<number,ResponseDraft>>(()=>Object.fromEntries(Object.entries(attempt.draft).map(([k,v])=>[k,{body:v.body,choices:v.choices,stored:v.files}]))),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  function update(q:number,v:ResponseDraft){notify('');setValues(old=>({...old,[q]:{...old[q],...v}}))}
  const [now,tick]=useState(Date.now),[status,notify]=useState('')
  React.useEffect(()=>{if(!attempt.expires)return;const timer=setInterval(()=>tick(Date.now()),500);return ()=>clearInterval(timer)},[attempt.expires])
  const seconds=attempt.expires?Math.max(0,Math.ceil((Date.parse(attempt.expires)-now)/1000)):null
  const uploaded=React.useRef(new WeakMap<File,number>())
  async function submit(save=false){
    setBusy(true);setError('')
    try{
      const answers:Record<number,unknown>={}
      for(const [i,q] of questions.entries()){
        const v=values[q.id]??{}
        if(!save&&(q.kind==='short'?!v.body?.trim()&&!v.files?.length&&!v.stored?.length:!v.choices?.length)) throw Error('请完成第 '+(i+1)+' 题。')
        const files=[...(v.stored??[])]
        for(const file of v.files??[]){
          let id=uploaded.current.get(file)
          if(id===undefined){id=(await upload(file)).id;uploaded.current.set(file,id)}
          files.push(id)
        }
        answers[q.id]={body:v.body??'',choices:v.choices??[],files}
      }
      if(await act('/tasks/'+id+(save?'/draft':'/submit'),answers) && save)notify('草稿已保存，可返回主页后继续作答。')
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <>{seconds!==null&&<p>到时自动提交最后一次保存的作答。{attempt.saved_at?"上次保存："+new Date(attempt.saved_at).toLocaleTimeString():Object.keys(attempt.draft).length?"已有保存的草稿":"尚未保存"}</p>}{seconds!==null&&<div className="timer" role="timer">{seconds===0?'作答时间已结束':'剩余时间　'+Math.floor(seconds/60)+':'+String(seconds%60).padStart(2,'0')}</div>}{questions.map((q,i)=><section className="question-card" key={q.id}><Prompt q={q} i={i}/><div className="question-zone response-zone"><h4>{q.kind==='short'?'我的作答':'选择答案'}</h4>
    {q.kind==='short'?<><Input.TextArea rows={3} placeholder="填写答案，也可以仅上传附件" value={values[q.id]?.body??''} onChange={e=>update(q.id,{body:e.target.value})}/>
      {(values[q.id]?.stored??[]).map(f=><a key={f} href={'/api/files/'+f} target="_blank" rel="noreferrer">已保存附件 #{f}　</a>)}
      <label>答案附件（可多选，每个最大 8 MB）<input type="file" multiple onChange={e=>update(q.id,{files:Array.from(e.target.files??[])})}/></label></>:
      <Choices kind={q.kind} options={q.options} value={values[q.id]?.choices??[]} onChange={choices=>update(q.id,{choices})}/>}
    </div><StudyTools q={q} act={act}/></section>)}
    {error&&<Alert type="error" message={error}/>}{status&&<p role="status">{status}</p>}<Space><Button disabled={seconds===0||busy} onClick={()=>submit(true)}>保存作答</Button><Button type="primary" disabled={seconds===0} loading={busy} onClick={()=>submit()}>提交答案</Button></Space></>
}

