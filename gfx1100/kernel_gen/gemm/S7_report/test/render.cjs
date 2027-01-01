// Execute the shipped inline script with a minimal DOM, without a network or GPU.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {pathToFileURL} = require('node:url');
const html = fs.readFileSync('index.html', 'utf8');
const data = JSON.parse(html.split('type="application/json">')[1].split('</script>')[0]);
const script = html.split('<script>')[1].split('</script>')[0];
const location = pathToFileURL('index.html');
const options = [];
const nodes = {data: {textContent: JSON.stringify(data)}, pick: {
  add(o) {options.push(o); if (o.selected) this.selectedIndex = o.value;}
}};
const document = {getElementById(id) {return nodes[id] ??= {};}, querySelectorAll() {return [];}};
const context = vm.createContext({URL, location, document,
  Option: class {constructor(label, value, _, selected) {Object.assign(this,{label,value,selected});}},
  window: {addEventListener() {}}
});
vm.runInContext(script, context);
assert.equal(options.length, data.candidates.length);
const winner = data.candidates[nodes.pick.selectedIndex];
assert.equal(winner.symbol, data.winner.symbol);
for (const [i,c] of data.candidates.entries()) {
  nodes.pick.selectedIndex = i;
  nodes.pick.onchange();
  const path = 'assets/'+c.symbol+'/pipeline.html';
  assert(nodes.content.innerHTML.includes('src="'+path+'"'));
  assert(fs.statSync(path).isFile());
}
location.hash = '#result';
vm.runInContext('render()', context);
const result = nodes.content.innerHTML;
assert(nodes.panel.hidden);
assert(!/周期差距|周期预排布|<iframe|每个设计的独立确认/.test(result));
assert(!result.includes("整核对比"));
location.hash = '#bench';
vm.runInContext('render()', context);
const bench = nodes.content.innerHTML;
assert(nodes.panel.hidden && !bench.includes('最终交付'));
assert(bench.includes("整核对比 · 最终 ASM 与 PyTorch"));
assert(bench.includes("llama.cpp、Ollama 与 rocWMMA"));
assert.equal((bench.match(/<table>/g)||[]).length, Number(!data.comparison.error)+Number(!data.external.error));
if (!data.external.error) assert(bench.includes("hipBLAS GemmEx 调用复现") && bench.includes("rocWMMA · 自编"));
if (data.comparison.error) assert(bench.includes(data.comparison.error));
else assert(bench.includes("数值校验通过") && bench.includes("有效带宽</th>"));
location.hash = '#result';
const rows = result.split('</section>')[0].split('class="cells"').slice(1);
assert.deepEqual(rows.map(r=>r.split('class="cell"').length-1), [4,3,2,2]);
const links = [...result.split('最终交付')[1].matchAll(/href="([^"]+)"/g)].map(x=>x[1]);
const expected = ['.hip','.s','.flat.s'].map(ext=>'baseline/'+winner.kernel+ext);
if (data.prescheduled) expected.push(data.prescheduled);
expected.push(data.assembly);
if (data.host) expected.push(data.bundle);
expected.push('ttrace/');
assert.deepEqual(links, expected);
for (const path of links) assert(fs.existsSync(path), path);
vm.runInContext("W.stage='asm'; render()", context);
assert(nodes.content.innerHTML.includes('基准胜出'));
