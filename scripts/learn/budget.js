function render(ctx) {
  const row = ctx.selectedRows[0]
  async function calculate({ budget, actual }) {
    return ctx.runServer({ budget, actual })
  }
  const panel = ctx.root
  panel.style.cssText = 'color:#15284a;padding:16px 14px;border-radius:14px;background:#edf4ff;font:14px system-ui'
  const label = document.createElement('div')
  label.style.cssText = 'font-weight:650;margin-bottom:12px'
  label.textContent = row ? row.name + '  ·  预算试算' : '请先勾选一条项目记录'
  panel.replaceChildren(label)
  if (!row) return
  const button = document.createElement('button')
  button.style.cssText = 'background:#275fe8;color:white;padding:9px 16px;border:0;border-radius:8px;cursor:pointer;font:600 14px system-ui'
  button.textContent = '试算余额'
  const result = document.createElement('strong')
  result.style.cssText = 'font-size:17px;margin-left:12px;color:#12604a'
  result.textContent = row.budget + ' − ' + row.actual + ' 万元'
  panel.append(button, result)
  button.onclick = async () => {
    let value
    try { value = await calculate(row) }
    catch { result.textContent = '试算未完成'; return }
    result.textContent = '剩余  ' + value + ' 万元'
  }
}
