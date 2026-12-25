function invoke(path, data, token) {
  return new Promise((resolve,reject) => wx.request({
    url:getApp().globalData.base + path, method:"POST", data,
    header: token ? {Authorization:"Bearer "+token} : {},
    success: r=>r.statusCode===200 ? resolve(r.data) : reject(r.statusCode),
    fail:reject
  }))
}
const codes=["zh","zh-tw","ja","ko","en"]
const names=["简体中文","繁體中文","日本語","한국어","English"]
const labels=[
 ["资料","最佳","最近","同步","档案","关联","登录","发送","查询中…","请求失败，请重试","歌名","序号"],
 ["資料","最佳","最近","同步","檔案","連結","登入","傳送","查詢中…","請求失敗，請重試","曲名","序號"],
 ["プロフィール","ベスト","最近","同期","切替","連携","ログイン","送信","検索中…","再試行してください","曲名","番号"],
 ["프로필","베스트","최근","동기화","전환","연결","로그인","보내기","조회 중…","다시 시도하세요","곡명","번호"],
 ["Profile","Best","Recent","Sync","Profiles","Link","Sign in","Send","Loading…","Please retry","title","number"]
]
Page({
  data: { names,index:0,labels:labels[0],text:"",busy:false,cmd:"",buttons:["profile","b50","recent","sync","profiles","link","login"] },
  onLoad(){
    const locale=(wx.getStorageSync("language") || wx.getSystemInfoSync().language).toLowerCase().replace("_","-")
    const index=Math.max(0,codes.indexOf(locale==="zh-cn"?"zh":locale))
    this.setData({index,labels:labels[index]})
    this.run("profile")
  },
  language(e){
    const index=Number(e.detail.value)
    wx.setStorageSync("language",codes[index])
    this.setData({index,labels:labels[index]})
    this.run("lang "+codes[index])
  },
  preview(e){wx.previewImage({current:e.currentTarget.dataset.url,urls:this.data.images})},
  type(e){this.setData({cmd:e.detail.value})},
  send(e){this.run(e.currentTarget.dataset.cmd || this.data.cmd)},
  async run(cmd) {
    if (!cmd || this.data.busy) return
    this.setData({busy:true,text:"",images:[]})
    try {
      for (let i=0;i<2;i++) {
        if(!this.token) {
          const code=await new Promise((resolve,reject)=>wx.login({success:r=>resolve(r.code),fail:reject}))
          this.token=(await invoke("/session",{code})).token
        }
        try {
          const {text,images=[]}=await invoke("/command",{text:cmd},this.token)
          this.setData({text,images,cmd:""})
          return
        } catch (e) {
          if (e!==401 || i>0) throw e
          this.token=null
        }
      }
    } catch { this.setData({text:this.data.labels[9]}) }
    finally { this.setData({busy:false}) }
  }
})
