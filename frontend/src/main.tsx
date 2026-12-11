import React,{useEffect,useRef,useState} from 'react'
import {createRoot} from 'react-dom/client'
import {Alert,AutoComplete,Button,Card,ConfigProvider,Form,Input,InputNumber,Select,Space,Tag} from 'antd'
import {type TeacherDraft,type Attempt,answerText,Choices,ReviewOptions,AnswerSheet,Discussion,Prompt,Publish,StudyTools,type Q as Question} from './Learning'
import {SignalArt} from './SignalArt'
import './style.css'

type Reply={id:number,task:number,title:string,number:number,body:string,read_at:string|null}
type Submission={timed_out?:boolean,reviewed:boolean,student:string,id:number,name:string,total:number|null,answers:{question:number,body:string,files:{id:number,name:string}[],score:number|null}[]}
type Task={target_classes:string[]|null,after_review?:boolean,objective_only:boolean,attempt:Attempt|null,category:string,minutes:number|null,show_score:boolean,show_key:boolean,show_analysis:boolean,progress:{comparison?:{mine:number,average:number,highest:number,maximum:number,count:number},rank?:number,ranked?:number,finished:number,class_size:number,position:number|null},deadline?:string|null,id:number,title:string,questions:Question[],submissions:Submission[],maximum:number,graded:number,average:number|null,passed:number|null}
type Classroom={id:number,name:string,count?:number,invite?:string,teacher?:string}
type Desk={memberships:Record<string,string[]>,classes:Classroom[],demo:boolean,drafts?:TeacherDraft[],groups:Record<string,string>,students:Record<string,string>,name:string,teacher:boolean,tasks:Task[]}
type Action=(path:string,data:unknown)=>Promise<boolean>

async function api(path:string, data?:unknown){
  const res=await fetch('/api'+path,data===undefined?{cache:'no-store'}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})
  const status='HTTP '+res.status
  if(!res.headers.get('content-type')?.includes('application/json')){
    throw new Error('接口 /api'+path+' 未返回 JSON（'+status+'）。请稍后刷新重试。')
  }
  const body=await res.json().catch(()=>{
    throw new Error('接口 /api'+path+' 返回的数据为空或不完整（'+status+'）。请稍后重试。')
  })
  if(!res.ok) throw new Error(typeof body?.detail==='string'?body.detail:'请求失败（'+status+'），请检查输入或查看后端运行窗口。')
  return body
}

const LazyChart = React.lazy(() => import('./Chart'))

function Chart(props: React.ComponentProps<typeof LazyChart>) {
  return <React.Suspense fallback={<div role="status" style={{height:250}}>正在加载图表…</div>}>
    <LazyChart {...props}/>
  </React.Suspense>
}

function deadlineText(task:Task){
  if(!task.deadline) return '无截止时间'
  return new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).format(new Date(task.deadline))+' 截止（北京时间）'
}
function closed(task:Task){return !!task.deadline && Date.parse(task.deadline)<=Date.now()}
function studentStatus(task:Task){
  const submission=task.submissions[0]
  if(submission?.reviewed) return {kind:'reviewed',label:'已批阅',action:'查看批阅结果'}
  if(submission) return {kind:'submitted',label:'已完成 · 待批阅',action:'查看我的提交'}
  if(closed(task)||(task.attempt?.expires && Date.parse(task.attempt.expires)<=Date.now()))
    return {kind:'expired',label:'未完成 · 已截止',action:'已截止'}
  if(task.attempt) return {kind:'active',label:'正在作答',action:'继续作答'}
  return {kind:'pending',label:'待完成',action:'开始作答'}
}

function canSeeQuestionScore(task:Task,q:Question){
  return q.kind==='short'?!task.objective_only:Boolean(task.show_score)
}

function ClassResult({task}: {task:Task}){
  const p=task.progress
  const comparison=p.comparison
  const basis=task.objective_only?'客观题得分':comparison?.maximum===task.maximum?'任务总分':'主观题得分'
  return <Card title="本次任务 · 同班对比"><dl className="metrics">
    <div><dt>班级已提交</dt><dd>{p.finished} / {p.class_size} 人</dd></div>
    <div><dt>我的提交顺序</dt><dd>第 {p.position} 位</dd></div>
    {p.rank!=null&&<><div><dt>我的成绩排名</dt><dd>第 {p.rank} / {p.ranked} 名</dd></div>
    <div><dt>本班已批阅平均分</dt><dd>{task.average} 分</dd></div></>}
  </dl>{comparison&&<figure className="class-score-chart">
    <figcaption><strong>{basis}对比</strong> · 满分 {comparison.maximum} 分 · 本班已批阅 {comparison.count} 人</figcaption>
    <div className="class-score-bars">{[
      {label:'我的得分',value:comparison.mine},{label:'班级平均分',value:comparison.average},{label:'班级最高分',value:comparison.highest}
    ].map(({label,value})=><div className="class-score-column" key={label}>
      <div className="class-score-track"><div style={{height:100*value/comparison.maximum+'%'}}><b>{value} 分</b></div></div>
      <span>{label}</span>
    </div>)}</div>
  </figure>}</Card>
}

const teacherSections=[
  {id:'review',title:'学生答题与批阅',icon:'M4 5h10M4 10h7M4 15h4m3 1 1-4 7-7 3 3-7 7-4 1Z'},
  {id:'statistics',title:'班级总体答题情况',icon:'M4 3v17h17M8 16v-4m5 4V6m5 10V9'},
  {id:'discussion',title:'答疑区',icon:'M3 4h15v10H9l-5 4v-4H3V4Zm17 5h1v12l-5-3h-5'},
  {id:'questions',title:'题目与参考答案',icon:'M12 6C9 4 6 4 3 5v14c3-1 6-1 9 1 3-2 6-2 9-1V5c-3-1-6-1-9 1Zm0 0v14'}
] as const
type TeacherArea=typeof teacherSections[number]['id']
const teacherMenuUrl=(id:number)=>'#/teacher/tasks/'+id

function TeacherTaskList({tasks,selectedId,groups}:{tasks:Task[],selectedId?:number,groups:Record<string,string[]>}){
  const [query,setQuery]=useState(''),[filter,setFilter]=useState('全部')
  const search=query.trim().toLocaleLowerCase()
  const matches=tasks.filter(t=>t.title.toLocaleLowerCase().includes(search)&&
    (filter==='全部'||filter===t.category||(filter==='待批阅'&&t.submissions.length>t.graded)))
  return <Card className="task-library" title="作业与考试" extra={<span>{tasks.length} 项</span>}>
    <Input type="search" allowClear aria-label="搜索任务名称" placeholder="搜索任务名称" value={query} onChange={e=>setQuery(e.target.value)}/>
    <div className="task-filters" role="group" aria-label="筛选任务">
      {['全部','作业','考试','待批阅'].map(label=><button type="button" key={label} aria-pressed={filter===label} onClick={()=>setFilter(label)}>{label}</button>)}
    </div>
    <nav className="task-index" aria-label="选择作业或考试">
      {matches.map(t=>{
        const pending=t.submissions.length-t.graded
        return <a key={t.id} href={teacherMenuUrl(t.id)} aria-current={selectedId===t.id?'page':undefined}>
          <span className="task-index-status"><span>{t.category}</span>
            <b className={pending?'has-work':''}>{pending?'待批阅 '+pending+' 份':t.graded?'已提交均已批阅':'待提交'}</b></span>
          <strong>{t.title}</strong>
          <small>{t.questions.length} 题 · {t.maximum} 分 · {t.minutes?t.minutes+' 分钟':'不限时'}</small>
          <small>{t.deadline?'截止 '+deadlineText(t).replace(' 截止（北京时间）','')+'（北京时间）':'无截止时间'}</small>
          <span className="task-index-progress">已提交 {t.submissions.length} / {Object.values(groups).filter(g=>!t.target_classes||g.some(name=>t.target_classes!.includes(name))).length} 人</span>
        </a>
      })}
    </nav>
    {!matches.length&&<p role="status">{tasks.length?'没有符合条件的任务。':'暂无已发布的任务。'}{tasks.length>0&&<Button type="link" onClick={()=>{setQuery('');setFilter('全部')}}>清除筛选</Button>}</p>}
  </Card>
}

function TeacherMenu({task}:{task:Task}){
  const questionsAsked=task.questions.reduce((count,q)=>count+q.messages.filter(m=>m.author!=='teacher').length,0)
  const summaries={
    review:(task.submissions.length-task.graded)+' 份待批阅',
    statistics:task.submissions.length+' 人已提交',
    discussion:questionsAsked+' 条学生提问',
    questions:task.questions.length+' 道题 · 共 '+task.maximum+' 分'
  }
  return <Card title={task.title} extra={<Tag>{task.category}</Tag>}>
    <p className="deadline">{deadlineText(task)}</p>
    <p>投放班级　{task.target_classes?.join('、')??'全部班级'}</p>
    <nav className="teacher-menu" aria-label="任务功能">{teacherSections.map(item=>
      <a key={item.id} className={'menu-tile menu-'+item.id} href={teacherMenuUrl(task.id)+'/'+item.id}>
        <span className="menu-icon"><svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={item.icon}/></svg></span>
        <span className="menu-label"><strong>{item.title}</strong><small>{summaries[item.id]}</small></span>
        <span className="menu-arrow" aria-hidden="true">→</span>
      </a>)}</nav>
  </Card>
}

function studentScore(task:Task, submission:Submission){
  if(submission.total!=null) return '总得分 '+submission.total+' / '+task.maximum+' 分'
  const visibleQuestions=task.questions.filter(q=>canSeeQuestionScore(task,q))
  const scores=new Map(submission.answers.map(a=>[a.question,a.score]))
  if(visibleQuestions.length && visibleQuestions.every(q=>scores.get(q.id)!=null)){
    const label=task.objective_only?'客观题得分':!task.show_score?'主观题得分':'得分'
    const earned=visibleQuestions.reduce((sum,q)=>sum+scores.get(q.id)!,0)
    const possible=visibleQuestions.reduce((sum,q)=>sum+q.maximum,0)
    return label+' '+earned+' / '+possible+' 分'
  }
  return submission.reviewed?'已批阅':'已完成 · 待批阅'
}

function TaskDetail({t,teacher,act,students,groups,area}:{area?:TeacherArea,groups:Record<string,string[]>,students:Record<string,string>,t:Task,teacher:boolean,act:Action}){
  const own=t.submissions[0]
  const [group,setGroup]=useState(''),[student,setStudent]=useState<string>()
  const roster=Object.fromEntries(Object.entries(students).filter(([id])=>(!t.target_classes||groups[id]?.some(name=>t.target_classes!.includes(name)))&&(!group||groups[id]?.includes(group))))
  const submissions=t.submissions.filter(s=>!group||groups[s.student]?.includes(group))
  const pending=submissions.filter(s=>!s.reviewed)
  const selectedStudent=student??pending[0]?.student
  const visible=teacher?submissions.filter(s=>s.student===selectedStudent):t.submissions
  const graded=submissions.filter(s=>s.total!==null)
  const rates=t.questions.map(q=>{
    const scores=submissions.flatMap(s=>s.answers.filter(a=>a.question===q.id&&a.score!==null).map(a=>a.score!))
    return scores.length?Math.round(100*scores.reduce((a,b)=>a+b,0)/scores.length/q.maximum):null
  })
  return <><Card title={t.title} extra={<Tag>{t.maximum} 分</Tag>}>
    <p className="deadline">{deadlineText(t)}</p>
    {teacher&&area&&area!=='questions'&&<label className="review-filter">班级<Select value={group} options={['',...(t.target_classes??new Set(Object.values(groups).flat()))].map(value=>({value,label:value||'全部班级'}))} onChange={v=>{setGroup(v);setStudent(undefined)}}/></label>}
    {teacher&&area==='questions'&&t.questions.map((q,i)=><section className="exercise" key={q.id}><Prompt q={q} i={i}/><ReviewOptions q={q}/>{q.kind==='short'&&<p className="answer">参考答案　{q.reference||'未填写'}</p>}{q.explanation&&<p className="answer">解析　{q.explanation}</p>}</section>)}
    {teacher&&area==='review'&&<>
      <section className={'review-queue'+(pending.length?' has-pending':'')} aria-label="待批阅答卷">
        <h3>待批阅 <span>{pending.length} 份</span></h3>
        {pending.length>0&&<Space wrap>{pending.map(s=><Button key={s.id} aria-pressed={s.student===selectedStudent}
          onClick={()=>setStudent(s.student)}>{s.name}</Button>)}</Space>}
      </section>
      <label className="review-filter">学生<Select showSearch optionFilterProp="label" value={selectedStudent}
        placeholder="选择学生查看答卷" onChange={setStudent} options={[
          ...pending.map(s=>({value:s.student,label:s.name+' · 待批阅'})),
          ...graded.map(s=>({value:s.student,label:s.name+' · 已批阅'})),
          ...Object.entries(roster).filter(([id])=>!submissions.some(s=>s.student===id)).map(([value,name])=>({value,label:name+' · 未提交'}))
        ]}/></label></>}
    {(!teacher||area==='review'&&selectedStudent)&&<>
    {!teacher&&!own&&closed(t)?<Alert message="作业已截止" type="info"/>:!teacher&&!own&&t.attempt?<AnswerSheet attempt={t.attempt} id={t.id} questions={t.questions} act={act}/>:
      <><p>{teacher?'学生答卷':'我的提交'}</p>{!visible.length&&<p>该学生尚未提交本次作业。</p>}{visible.map(s=><Form key={s.id} layout="vertical" className="submission" onFinish={v=>act('/submissions/'+s.id+'/grade',v)}>
        <h3>{s.name} {s.timed_out&&<Tag color="orange">超时自动交卷</Tag>}<Tag color={teacher&&!s.reviewed?'orange':undefined}>{!teacher?studentScore(t,s):!s.reviewed?'待批阅':s.total+' / '+t.maximum+' 分'}</Tag></h3>
        {s.answers.map((a,i)=>{const q=t.questions.find(q=>q.id===a.question)!
          const showScore=canSeeQuestionScore(t,q)
          return <section key={q.id} className="question-card" aria-label={'第 '+(i+1)+' 题'}>
            <Prompt q={q} i={i}/>
            {q.options.length>0&&<div className="question-zone"><h4>题目选项</h4>
              <ReviewOptions q={teacher||t.show_key?q:{...q,solution:undefined}}/></div>}
            <div className="question-zone response-zone"><h4>{teacher?'学生作答':'我的作答'}</h4>
              {s.timed_out&&!a.body&&!a.files.length&&<p>未作答</p>}{a.body&&<p>{answerText(q,a.body)}</p>}
              {a.files.map(f=><p key={f.id}><a href={'/api/files/'+f.id} target="_blank" rel="noreferrer">{f.name}</a></p>)}
              {teacher?<Form.Item name={String(q.id)} label={'得分（满分 '+q.maximum+'）'} initialValue={a.score} rules={[{required:true,message:'请填写分数'}]}><InputNumber min={0} max={q.maximum} precision={0}/></Form.Item>:
                showScore&&<p className="question-score">{a.score==null?'待批阅 · 本题满分 '+q.maximum+' 分':'本题得分 '+a.score+' / '+q.maximum+' 分'}</p>}
            </div>
            {!teacher&&<>
              {Boolean(t.show_key)&&q.kind==='short'&&q.reference&&<div className="question-zone"><h4>参考答案</h4><p>{q.reference}</p></div>}
              {Boolean(t.show_analysis)&&q.explanation&&<div className="question-zone"><h4>解析</h4><p>{q.explanation}</p></div>}
              <StudyTools q={q} act={act}/>
            </>}
          </section>})}
        {teacher&&<Button htmlType="submit" type="primary">保存评分</Button>}</Form>)}</>}
    </>}
    {teacher&&area==='discussion'&&<Discussion key={group} questions={t.questions} students={roster} act={act}/>}
    {teacher&&area==='statistics'&&<section><dl className="metrics">
      <div><dt>已提交 / 应提交</dt><dd>{submissions.length} / {Object.keys(roster).length}</dd></div>
      <div><dt>已评分</dt><dd>{graded.length} 份</dd></div>
      <div><dt>平均总分</dt><dd>{graded.length?(graded.reduce((n,s)=>n+s.total!,0)/graded.length).toFixed(1):'—'}</dd></div>
      <div><dt>及格率</dt><dd>{graded.length?Math.round(100*graded.filter(s=>s.total!>=0.6*t.maximum).length/graded.length)+'%':'—'}</dd></div>
    </dl>{rates.some(r=>r!==null)&&<Chart labels={t.questions.map((_,i)=>'第 '+(i+1)+' 题')} series={[{name:'已评分答案平均得分率',data:rates}]}/>}
    {graded.length>0&&<p>成绩分布　{['低于60','60–79','80–89','90及以上'].map((label,i)=><Tag key={label}>{label}：{graded.filter(s=>{const v=100*s.total!/t.maximum;return v>=[0,60,80,90][i]&&v<[60,80,90,101][i]}).length} 人</Tag>)}</p>}</section>}
  </Card></>
}

const outdatedBackend = '当前入口连接的是旧版课程服务。'

type DemoAccount={account:string,password:string,name:string,role:'teacher'|'student'}

function LoginPanel({act,busy,notice}:{act:Action,busy:boolean,notice:React.ReactNode}){
  const [role,setRole]=useState<DemoAccount['role']>()
  const [mode,setMode]=useState<'login'|'register'>('login')
  const [registered,setRegistered]=useState(false),[error,setError]=useState(''),[saving,setSaving]=useState(false)
  const [accounts,setAccounts]=useState<DemoAccount[]>([])
  const [form]=Form.useForm()
  useEffect(()=>{
    if(role&&mode==='login')api('/demo-accounts').then(setAccounts).catch(()=>setAccounts([]))
  },[role,mode])
  const choices=accounts.filter(a=>a.role===role)
  const identity=role==='teacher'?'教师':'学生'
  function changeMode(next:typeof mode){form.resetFields();setError('');setRegistered(false);setMode(next)}
  async function submit(values:Record<string,string>){
    setError('');setSaving(true)
    try{
      if(mode==='login')await act('/login',{...values,role})
      else{
        await api('/register',{...values,role})
        changeMode('login');form.setFieldValue('account',values.account.trim());setRegistered(true)
      }
    }catch(e){setError((e as Error).message)}finally{setSaving(false)}
  }
  const heading=!role?'选择登录身份':identity+(mode==='register'?'注册':'登录')
  return <Card className="login" title={<h2>{heading}</h2>}>
    {notice}{error&&<Alert type="error" message={error}/>}
    {!role?<div className="identity-actions">
      <Button type="primary" block onClick={()=>setRole('teacher')}>教师入口</Button>
      <Button block onClick={()=>setRole('student')}>学生入口</Button>
      <div className="visitor-actions"><span>参观体验</span><Space wrap>
        <Button disabled={busy} onClick={()=>act('/demo/teacher',{})}>体验教师端</Button>
        <Button disabled={busy} onClick={()=>act('/demo/student',{})}>体验学生端</Button>
      </Space></div></div>:<>{registered&&<Alert type="success" showIcon message="注册成功，请使用新账号登录。"/>}<Form form={form} layout="vertical" onFinish={submit}>
      {mode==='register'&&<Form.Item name="name" label="姓名" rules={[{required:true,whitespace:true}]}><Input maxLength={64}/></Form.Item>}
      <Form.Item label="账号" name="account" rules={[{required:true,message:'请输入账号'}]}>
        {mode==='login'?<AutoComplete placeholder="输入账号" options={choices.map(a=>({value:a.account,label:a.name+' · '+a.account}))}
          filterOption={(v,o)=>String(o?.label).toLowerCase().includes(v.toLowerCase())} onSelect={v=>form.setFieldValue('password',choices.find(a=>a.account===v)?.password)}/>:
        <Input placeholder={mode==='register'?'3–64 位字母、数字、点、横线或下划线':'输入注册账号'}/>}
      </Form.Item>
      <Form.Item label="密码" name="password" rules={[{required:true,message:'请输入密码'},...(mode==='login'?[]:[{min:8,message:'至少输入 8 个字符'}])]}>
        {mode==='login'&&choices.length>0?<AutoComplete options={choices.map(a=>({value:a.password,label:a.password}))}><Input type="password" autoComplete="current-password"/></AutoComplete>:
        <Input.Password autoComplete={mode==='login'?'current-password':'new-password'}/>}
      </Form.Item>
      <Button block type="primary" htmlType="submit" loading={busy||saving}>{mode==='login'?'登录':'创建'+identity+'账号'}</Button>
    </Form><Space wrap><Button type="link" onClick={()=>changeMode(mode==='login'?'register':'login')}>{mode==='login'?'注册账号':'返回登录'}</Button>
    <Button type="link" onClick={()=>{changeMode('login');setRole(undefined)}}>切换身份</Button></Space></>}
  </Card>
}

function Classes({desk,act}:{desk:Desk,act:Action}){
  const [value,setValue]=useState(''),[busy,setBusy]=useState(false),[message,setMessage]=useState('')
  const teacher=desk.teacher
  async function submit(){
    setBusy(true);setMessage('')
    try{
      if(await act(teacher?'/classes':'/classes/join',teacher?{name:value}:{invite:value})){
        setValue('');setMessage(teacher?'班级已创建，可将邀请码发给学生。':'入班成功，返回主页可查看班级任务。')
      }
    }finally{setBusy(false)}
  }
  return <section className="class-workspace">
    <Card title={teacher?'创建班级':'凭邀请码加入班级'}><form className="class-entry" onSubmit={e=>{e.preventDefault();submit()}}>
      <label>{teacher?'班级名称':'教师提供的邀请码'}<Input required value={value} onChange={e=>setValue(e.target.value)} maxLength={teacher?80:64}/></label>
      <Button type="primary" htmlType="submit" disabled={!value.trim()} loading={busy}>{teacher?'创建班级':'加入班级'}</Button>
    </form>{message&&<p role="status">{message}</p>}</Card>
    <Card title={'我的班级（'+desk.classes.length+'）'}>{!desk.classes.length&&<p>{teacher?'创建班级后，邀请码会显示在这里。':'向授课教师索取邀请码后即可加入。'}</p>}
      {desk.classes.map(c=><div className="class-item" key={c.id}><div><strong>{c.name}</strong><small>{teacher?c.count+' 名学生':'授课教师 · '+c.teacher}</small></div>
        {c.invite&&<Space wrap><span>邀请码</span><code className="invite-code">{c.invite}</code><Button size="small" onClick={async()=>{
          try{await navigator.clipboard.writeText(c.invite!);setMessage('邀请码已复制。')}catch{setMessage('请选中邀请码并复制。')}
        }}>复制</Button></Space>}</div>)}</Card></section>
}

type RetryFeedback={correct:boolean|null,solution?:number[],reference?:string,explanation?:string}

function RetryQuestion({q,i,task,act}:{q:Question,i:number,task:Task,act:Action}){
  const [phase,setPhase]=useState<'idle'|'answer'|'result'>('idle')
  const [choices,setChoices]=useState<number[]>([]),[body,setBody]=useState('')
  const [result,setResult]=useState<RetryFeedback>(),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  const own=task.submissions[0]
  const locked=!own?'提交原任务后可重做':task.after_review&&!own.reviewed?'批阅完成后可重做':''
  function start(){setBody('');setChoices([]);setResult(undefined);setError('');setPhase('answer')}
  async function submit(){
    setBusy(true);setError('')
    try{
      const feedback=await api('/questions/'+q.id+'/retry',{choices,body})
      setResult(feedback);setPhase('result')
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <section className="question-card"><a href={'#/tasks/'+task.id}>{task.title}</a><Prompt q={q} i={i}/>
    {phase==='idle'?<Button disabled={!!locked} onClick={start}>{locked||'重做此题'}</Button>:
      phase==='answer'?<div className="question-zone response-zone"><h4>重新作答</h4>
        {q.kind==='short'?<textarea aria-label="重做答案" rows={4} value={body} onChange={e=>setBody(e.target.value)}/>:
          <Choices kind={q.kind} options={q.options} value={choices} onChange={setChoices}/>}
        <Button type="primary" loading={busy} disabled={q.kind==='short'?!body.trim():choices.length===0} onClick={submit}>提交本题</Button>
      </div>:result&&<div className="question-zone">
        <Alert showIcon type={result.correct===null?'info':result.correct?'success':'warning'}
          message={result.correct===null?(result.solution?'已提交，可自行核对答案':'重做已提交'):result.correct?'回答正确':'回答有误，已保留在错题本'}/>
        <p>我的答案　{q.kind==='short'?body:answerText(q,choices.map(i=>q.options[i]).join('、'))}</p>
        {result.solution&&<><h4>标准答案</h4>{q.kind==='short'?<p>{result.reference||'教师未填写参考答案'}</p>:<ReviewOptions q={{...q,solution:result.solution}}/>}</>}
        {result.explanation&&<><h4>解析</h4><p>{result.explanation}</p></>}
        <Space wrap><Button onClick={start}>再做一次</Button>
          <Button onClick={()=>setPhase('idle')}>保留在错题本</Button>
          {result.correct!==false&&<Button onClick={()=>act('/questions/'+q.id+'/study',{favorite:false})}>移出错题本</Button>}
        </Space></div>}
    {error&&<Alert message={error} type="error"/>}<StudyTools q={q} act={act}/>
  </section>
}

function StudentImport({refresh}:{refresh:()=>Promise<void>}){
  const [file,setFile]=useState<File>(),[busy,setBusy]=useState(false)
  const [notice,setNotice]=useState(''),[error,setError]=useState('')
  const picker=useRef<HTMLInputElement>(null)
  async function upload(){
    if(!file||busy)return
    setBusy(true);setError('');setNotice('')
    try{
      const response=await fetch('/api/students/import',{method:'POST',body:file})
      const result=await response.json()
      if(!response.ok)throw Error(result.detail||'导入失败')
      setFile(undefined)
      if(picker.current)picker.current.value=''
      setNotice('已导入 '+result.count+' 名学生，涉及 '+result.classes+' 个班级。')
      await refresh()
    }catch(e){setError((e as Error).message)}finally{setBusy(false)}
  }
  return <Card title="从 Excel 导入学生">
    <p>在第一张工作表填写班级、姓名、账号、密码。账号和密码请使用文本格式，以保留前导零。</p>
    <p>支持 .xlsx，每次最多 500 人、4 MB。重复账号会提示所在行，整批校验通过后才会写入。</p>
    <Space wrap><Button href="/api/students/template">下载 Excel 模板</Button>
      <input ref={picker} aria-label="选择学生名单" type="file" accept=".xlsx" disabled={busy}
        onChange={e=>{setFile(e.target.files?.[0]);setError('');setNotice('')}}/>
      <Button type="primary" disabled={!file} loading={busy} onClick={upload}>导入学生</Button>
    </Space>
    {notice&&<Alert type="success" showIcon message={notice}/>}
    {error&&<Alert type="error" showIcon message={error}/>}
  </Card>
}

function App(){
  const [desk,setDesk]=useState<Desk|null>(null),[id,select]=useState<number>(),[error,fail]=useState(''),[busy,loading]=useState(false)
  const book=location.hash==='#/mistakes'
  const [route,setRoute]=useState(location.hash)
  useEffect(()=>{
    const sync=()=>{setRoute(location.hash);window.scrollTo(0,0)}
    window.addEventListener('hashchange',sync)
    return ()=>window.removeEventListener('hashchange',sync)
  },[])
  const classPage=route==='#/classes'
  const importing=desk?.teacher&&route==='#/students/import'
  const savedDraft=desk?.drafts?.find(d=>route==='#/assignments/draft/'+d.id)
  const editing=desk?.teacher && (route==='#/assignments/new'||!!savedDraft)
  const requestVersion=useRef(0)
  async function refresh(preferredId?:number){
    const version=++requestVersion.current
    const d:Desk=await api('/dashboard')
    if(version!==requestVersion.current)return
    if(!d.students || !Array.isArray(d.tasks) || d.tasks.some(t=>t.questions.some(q=>!Array.isArray(q.options)||!Array.isArray(q.messages)))){
      throw new Error(outdatedBackend)
    }
    setDesk(d)
    select(old=>d.tasks.find(t=>t.id===(preferredId??old))?.id??d.tasks[0]?.id)
  }
  useEffect(()=>{refresh().catch(e=>{if(e.message!=='请先登录。')fail(e.message)})},[])
  const isStudent=desk?.teacher===false
  useEffect(()=>{
    if(!isStudent||busy)return
    let inFlight=false
    const sync=async()=>{
      if(document.hidden||inFlight)return
      inFlight=true
      try{await refresh()}catch{/* Retry on the next tick or when the tab regains focus. */}
      finally{inFlight=false}
    }
    const timer=window.setInterval(sync,5000)
    window.addEventListener('focus',sync)
    document.addEventListener('visibilitychange',sync)
    return ()=>{
      window.clearInterval(timer)
      window.removeEventListener('focus',sync)
      document.removeEventListener('visibilitychange',sync)
    }
  },[isStudent,busy])
  const act:Action=async(path,data)=>{
    loading(true);fail('')
    try{const result=await api(path,data);if(path==='/logout'){requestVersion.current++;setDesk(null);select(undefined)}else await refresh(path==='/tasks'?result:undefined);if(path==='/tasks'||path==='/logout'||path==='/login'||path.startsWith('/demo/'))location.hash='';return true}
    catch(e){fail(String((e as Error).message));return false}finally{loading(false)}
  }
  const detailId=Number(route.match(/^#\/tasks\/(\d+)$/)?.[1])
  const teacherRoute=route.match(/^#\/teacher\/tasks\/(\d+)(?:\/([a-z]+))?$/)
  const selectedId=teacherRoute?Number(teacherRoute[1]):id
  const task=desk?.tasks.find(t=>t.id===(desk.teacher?selectedId:detailId))
  const section=desk?.teacher&&task?teacherSections.find(item=>item.id===teacherRoute?.[2]):undefined
  const errorNotice = error && <Alert type="error" message={error} showIcon
    description={error===outdatedBackend && ['127.0.0.1','localhost','course.localhost'].includes(location.hostname) && location.port!=='8010'
      ? <a href="http://127.0.0.1:8010/">进入新版课程工作台</a> : undefined}/>
  const [replies,setReplies]=useState<Reply[]>([])
  const [inboxError,setInboxError]=useState('')
  useEffect(()=>{
    if(!desk||desk.teacher){setReplies([]);setInboxError('');return}
    let stopped=false
    async function check(){
      try{
        const items:Reply[]=await api('/inbox')
        if(!stopped){setReplies(items);setInboxError('')}
      }catch(e){if(!stopped)setInboxError((e as Error).message)}
    }
    check()
    const timer=window.setInterval(check,30000)
    return ()=>{stopped=true;window.clearInterval(timer)}
  },[desk])
  const unread=replies.filter(r=>!r.read_at).length
  return <ConfigProvider theme={{token:{colorPrimary:'#5847b7',colorText:'#222131',colorBorder:'#d7d5e0',borderRadius:10,controlHeight:40,fontFamily:'Inter, Microsoft YaHei, system-ui, sans-serif'}}}><header><div className="brand"><i className="mark" aria-hidden="true">∿</i>课程考试管理系统</div>{desk&&<Space>{desk.demo&&<Tag>参观体验</Tag>}{desk.name}<Button size="small" onClick={()=>act('/logout',{})}>退出</Button></Space>}</header>
    <main className={desk?'workspace':'entry'} aria-busy={busy}>{desk?<div className="desk-title"><h1>{classPage?'我的班级':importing?'导入学生':editing?'发布作业或考试':desk.teacher?(section?.title??'教学管理'):'我的学习'}</h1>{section&&task?<Button href={teacherMenuUrl(task.id)}>← 返回任务菜单</Button>:editing||importing||classPage?<Button href="#">返回主页</Button>:<Space wrap>{!desk.teacher&&<nav className="student-shortcuts" aria-label="学习工具">
      <a href="#/inbox" title="小信箱" aria-label={'小信箱，'+unread+' 条未读'} aria-current={route==='#/inbox'?'page':undefined}><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="3"/><path d="m4 7 8 6 8-6"/></svg>{unread>0&&<b>{unread}</b>}</a>
      <a href="#/mistakes" title="我的错题本" aria-label="我的错题本" aria-current={book?'page':undefined}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 4h14v16H7a2 2 0 0 1-2-2V4Zm0 13h14M10 4v7l2-2 2 2V4"/></svg></a>
      </nav>}<Button href="#/classes">我的班级</Button><span>共 {desk.tasks.length} 项任务</span><Button onClick={()=>refresh().catch(e=>fail(e.message))}>刷新消息</Button></Space>}</div>:<section className="cover"><div className="cover-copy"><h1>课程考试<br/>管理系统</h1><p>作业与成绩</p></div><SignalArt/></section>}{desk&&errorNotice}
    {!desk?<LoginPanel act={act} busy={busy} notice={errorNotice}/>:
    classPage?<Classes desk={desk} act={act}/>:importing?<StudentImport refresh={refresh}/>:section&&task?<div className="teacher-detail"><TaskDetail key={task.id+section.id} area={section.id} t={task} students={desk.students} groups={desk.memberships} teacher act={act}/></div>:editing?<Publish key={savedDraft?.id??'new'} saved={savedDraft} classes={desk.classes.map(c=>c.name)} act={act}/>:!desk.teacher&&route==='#/inbox'?<div className="student-tasks">
      <Button href="#">返回任务主页</Button><Card title="小信箱" extra={<span>{unread} 条未读</span>}>
      {inboxError&&<Alert type="error" message={inboxError}/>}
      {!replies.length&&!inboxError&&<p>还没有老师的答疑回复。</p>}
      {replies.map(r=><section className="mail-reply" key={r.id}>
        <Space wrap><Tag color={r.read_at?undefined:'blue'}>{r.read_at?'已读':'未读'}</Tag><strong>{r.title} · 第 {r.number} 题</strong></Space>
        <p>{r.body}</p><Space wrap><Button href={'#/tasks/'+r.task}>查看任务</Button>
        {!r.read_at&&<Button disabled={busy} onClick={()=>act('/inbox/'+r.id+'/read',{})}>标为已读</Button>}</Space>
      </section>)}</Card></div>:!desk.teacher&&!book?<div className="student-tasks">
      {task?<><Button href="#">返回任务主页</Button>{task.submissions.length||task.attempt?<TaskDetail key={task.id} t={task} students={{}} groups={{}} teacher={false} act={act}/>:<Button onClick={()=>act('/tasks/'+task.id+'/start',{})}>开始作答</Button>}
      {task.submissions[0]?.reviewed&&<ClassResult task={task}/>}</>:<>

      {!desk.tasks.length&&<Card title="暂无学习任务">{desk.classes.length?'入班成功，教师发布任务后会显示在这里。':<Button type="primary" href="#/classes">凭邀请码加入班级</Button>}</Card>}
      {desk.tasks.map(t=>{
        const status=studentStatus(t)
        return <section key={t.id} className={'task-row task-'+status.kind}>
          <div><span className="task-state">{status.label}</span><h2>{t.title}</h2>
          <small>{t.category} · {deadlineText(t)} · {t.minutes?t.minutes+' 分钟':'不限时'}</small></div>
          <Button type={['pending','active','reviewed'].includes(status.kind)?'primary':'default'} disabled={status.kind==='expired'||busy}
            onClick={async()=>{if(t.submissions.length||t.attempt||await act('/tasks/'+t.id+'/start',{}))location.hash='/tasks/'+t.id}}>{status.action}</Button>
        </section>})}
      </>}</div>:!desk.teacher&&book?<div className="student-tasks"><Button href="#">返回任务主页</Button><Card title="我的错题本">
        {!desk.tasks.some(t=>t.questions.some(q=>q.favorite))&&<p>收藏题目后，可在这里逐题重做。</p>}
        {desk.tasks.flatMap(t=>t.questions.map((q,i)=>q.favorite?<RetryQuestion key={q.id} q={q} i={i} task={t} act={act}/>:null))}
      </Card></div>:<div className="layout"><aside><TeacherTaskList tasks={desk.tasks} selectedId={selectedId} groups={desk.memberships}/>
      <Button type="primary" block href="#/assignments/new">布置作业或考试</Button>{!desk.demo&&<Button block href="#/students/import">从 Excel 导入学生</Button>}{!!desk.drafts?.length&&<Card title="待发布草稿"><div className="teacher-drafts">{desk.drafts.map(d=><a key={d.id} href={'#/assignments/draft/'+d.id}><span>{d.title.trim()||'未命名'+d.category}</span><small>继续编辑</small></a>)}</div></Card>}</aside><article>{task?<TeacherMenu task={task}/>:<Card title="开始教学">{desk.classes.length?'发布第一项任务后，可在这里查看批阅与答疑。':<Button href="#/classes" type="primary">创建第一个班级</Button>}</Card>}
      </article></div>}</main></ConfigProvider>
}
createRoot(document.getElementById('root')!).render(<App/>)

