// The template describes every legal movement in the current period.
// Phase numbers in files match the visible P1, P2, ... labels.
function signalProgramRows(signals) {
  return signals.filter(c => c.cycle_seconds).flatMap(c => {
    const offset = ((c.cycle_start % c.cycle_seconds) + c.cycle_seconds) % c.cycle_seconds;
    return c.phases.flatMap(p => (p.movements ?? []).map(([from_link,to_link,turn]) => ({
      cross_id:c.cross_id, start_step:0, offset, phase:p.id+1, green:p.green,
      yellow:p.yellow ?? c.yellow, all_red:p.all_red ?? c.all_red, from_link, to_link, turn
    })));
  });
}

// The default editor rotates through one controlled incoming road per phase.
// Store integer seconds only. Red includes the all-red clearance.
function signalCycle(plan) {
  return plan.green.reduce((sum, green) => sum + green + plan.yellow + plan.all_red, 0);
}

// Preserve proportions while assigning whole seconds and respecting phase limits.
function distributeGreen(seconds, weights) {
  if (seconds < 5 * weights.length || seconds > 300 * weights.length) return null;
  const result = weights.map(() => 5);
  for (let left = seconds - 5 * weights.length; left > 0; --left) {
    let best = -1;
    for (let i = 0; i < weights.length; i++) {
      if (result[i] === 300) continue;
      if (best < 0 || weights[i] / (result[i] + .5) > weights[best] / (result[best] + .5)) best = i;
    }
    result[best]++;
  }
  return result;
}

function signalTimingEditor(prefix, initial, labels, onEdit) {
  const panel = document.createElement('div');
  panel.className = 'cycle-editor';
  const count = labels.length;
  let plan = initial;
  const grid = () => {
    const line = document.createElement('div');
    line.className = 'cycle-inputs';
    panel.append(line);
    return line;
  };
  const output = document.createElement('output');
  function field(line, name, caption, min, max, index) {
    const label = document.createElement('label');
    const input = document.createElement('input');
    input.type = 'number';
    input.required = true;
    input.min = min;
    input.max = max;
    input.step = name === 'ratio' ? 'any' : '1';
    const phase = index == null ? '' : 'P' + (index + 1) + ' ';
    input.setAttribute('aria-label', prefix + ' ' + phase + caption);
    label.append(caption, input);
    line.append(label);
    let before;
    input.onfocus = () => { before = plan; };
    input.oninput = () => {
      input.setCustomValidity('');
      const next = input.validity.valid && edit(before ?? plan, name, index, input.valueAsNumber);
      if (!next) {
        const message = '配时不可行。各相位绿灯须为 5–300 秒，黄灯和全红须为 1–30 秒。';
        input.setCustomValidity(message);
        output.textContent = message;
        return;
      }
      plan = next;
      render(input);
      onEdit?.(plan);
    };
    input.onblur = () => {
      before = null;
      if (input.validity.valid) render();
    };
    return input;
  }
  function edit(base, name, i, value) {
    const next = {...base, green: [...base.green]};
    const cycle = signalCycle(base);
    const budget = cycle - count * (base.yellow + base.all_red);
    if (name === 'cycle') {
      next.green = distributeGreen(budget + value - cycle, base.green);
      if (!next.green) return null;
    } else if (name === 'yellow' || name === 'all_red') {
      next[name] = value;
    } else if (name === 'green') {
      next.green[i] = value;
    } else {
      const target = name === 'ratio' ? Math.round(cycle * value / 100) : cycle - base.yellow - value;
      if (target < 5 || target > 300) return null;
      next.green[i] = target;
      if (count === 1) {
        next.all_red = cycle - target - next.yellow;
        if (next.all_red < 1 || next.all_red > 30) return null;
      } else {
        const others = distributeGreen(budget - target, base.green.filter((_, k) => i !== k));
        if (!others) return null;
        others.splice(i, 0, target);
        next.green = others;
      }
    }
    return next;
  }
  const head = grid();
  const cycle = field(head, 'cycle', '周期 / 秒', count * 7, count * 360);
  const yellow = field(head, 'yellow', '黄灯 / 秒', 1, 30);
  const allRed = field(head, 'all_red', '全红 / 秒', 1, 30);
  const help = document.createElement('p');
  help.textContent = '绿信比 = 绿灯时长 ÷ 周期。改红灯或比例时周期不变，按整秒分配。改绿灯、黄灯或全红时重算周期。';
  panel.append(help);
  const phases = labels.map((name, i) => {
    const title = document.createElement('strong');
    title.textContent = 'P' + (i + 1) + ' · ' + name;
    panel.append(title);
    const row = grid();
    return [field(row, 'green', '绿灯 / 秒', 5, 300, i),
            field(row, 'red', '红灯 / 秒', 1, count * 360, i),
            field(row, 'ratio', '绿信比 / %', 0, 100, i)];
  });
  panel.append(output);
  function render(active) {
    const seconds = signalCycle(plan);
    const show = (input, value) => {
      if (input === active) return;
      input.value = value;
      input.setCustomValidity('');
    };
    show(cycle, seconds);
    show(yellow, plan.yellow);
    show(allRed, plan.all_red);
    phases.forEach(([green, red, ratio], i) => {
      show(green, plan.green[i]);
      show(red, seconds - plan.green[i] - plan.yellow);
      show(ratio, +(100 * plan.green[i] / seconds).toFixed(2));
    });
    output.textContent = count + ' 个进口 · 总周期 ' + seconds + ' 秒 · 含黄灯和全红';
  }
  render();
  return {panel, read() {
    for (const input of panel.querySelectorAll('input')) if (!input.reportValidity()) return null;
    return plan;
  }};
}
