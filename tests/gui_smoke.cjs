// With the GUI running and Playwright available: node tests/gui_smoke.cjs [GUI URL]
const assert = require("node:assert/strict");
const {chromium} = require("playwright");

async function smoke() {
    const browser = await chromium.launch();
    try {
        const page = await browser.newPage();
        const errors = [];
        page.on("pageerror", error => errors.push(error.message));
        const click = name => page.getByRole("button", {name, exact: true}).click();
        await page.goto(process.argv[2] || "http://127.0.0.1:8765");
        await page.getByRole("button", {name: "west"}).waitFor();
        await click("UE");
        await page.locator("#map").click({position: {x: 175, y: 130}});
        assert.equal(await page.getByLabel("UE ID").inputValue(), "ue-1");
        await click("Delete");
        assert.equal(await page.locator("#objects button").count(), 3);
        await page.keyboard.press("Control+z");
        assert.equal(await page.locator("#objects button").count(), 4);

        await click("Simulation settings");
        await page.getByLabel("Duration (s)").fill("3.5");
        await click("Recorded metrics");
        const checked = page.locator("#settings input:checked");
        assert.equal(await checked.count(), 7);
        await click("Clear all");
        assert.equal(await checked.count(), 0);
        await click("Record all");
        assert.equal(await checked.count(), 7);
        await click("Beam management");
        await page.locator("#settings article:visible select").selectOption("sweep");
        await page.getByLabel("Sweep period (ms)").fill("50");
        await click("Recorded metrics");
        assert.equal(await checked.count(), 9);
        await click("Traffic");
        assert.equal(await page.getByLabel("Stop (s)").inputValue(), "3.5");
        await click("Use traffic groups");
        await click("Add traffic group");
        await page.getByLabel("Apply preset").selectOption("URLLC");
        await click("Scenario builder");
        await page.locator("#heat-key strong").waitFor();
        await click("Obstacles");
        await click("Polygon");
        for (const [x, y] of [[230, 180], [290, 180], [290, 240]])
            await page.locator("#map").click({position: {x, y}});
        await page.keyboard.press("Enter");
        await page.getByRole("combobox", {name: "Material"}).selectOption("metal");
        await page.locator("#fields input[type=range]").first().fill("60");
        await page.click("#map-options");
        await page.selectOption("#heat-mode", "difference");
        await page.check("#show-rays");
        await page.keyboard.press("Escape");
        await click("walker");
        await page.locator("#path-details").filter({hasText: "Gain"}).waitFor();
        await click("west");
        await page.getByLabel("Beam boresight (deg)").fill("90");
        await click("walker");
        await page.locator("#heat-key strong").filter({hasText: "Change vs free space"}).waitFor();
        const request = page.waitForRequest("**/api/validate");
        await click("Validate");
        const scenario = (await request).postDataJSON();
        assert.equal(scenario.channel.type, "obstacle");
        assert.deepEqual(scenario.beam, {model: "sweep", rows: 8, cols: 8, beams: 16,
            sweep_period_ns: 50000000, boresight_deg: {west: 90}});
        assert.equal(scenario.metrics.length, 10);
        assert.equal(scenario.obstacles[0].reflectivity, .6);
        assert.equal(scenario.obstacles[0].points_m.length, 3);
        assert.equal(scenario.duration_ns, 3500000000);
        assert.equal(scenario.traffic_groups[1].deadline_s, .001);
        await page.getByText("Scenario is valid.").waitFor();

        const status = {run_id: "a".repeat(32), state: "succeeded"};
        const csv = `run_id,seed,entity_id,peer_id,metric,time_ns,value,unit,direction
a,17,walker,west,interference_power,250000000,0,W/RB,downlink
a,17,walker,west,interference_power,500000000,1e-12,W/RB,downlink
a,17,walker,west,beam_index,500000000,7,index,
a,17,walker,,serving_cell,500000000,east,cell_id,
a,17,walker,,packet_delay,500000000,0.003,s,downlink`;
        await page.route("**/api/runs", route => route.fulfill({json: [status]}));
        await page.route(`**/api/runs/${status.run_id}`, route => route.fulfill({json: {status, scenario}}));
        await page.route("**/17/metrics", route => route.fulfill({json: {csv}}));
        await click("Results");
        await page.selectOption("#device", "walker");
        await page.locator("#path-details").filter({hasText: "Gain"}).waitFor();
        await page.selectOption("#overlay", "interference_power");
        const inspector = page.locator("#inspection");
        assert.doesNotMatch(await inspector.innerText(), /W\/RB/);
        await page.click("#next");
        assert.match(await inspector.innerText(), /0 W\/RB/);
        await page.keyboard.press("ArrowRight");
        assert.match(await inspector.innerText(), /1.00e-12 W\/RB/);
        assert.match(await inspector.innerText(), /east/);
        assert.match(await inspector.innerText(), /7 index/);
        assert.match(await inspector.innerText(), /3 ms/);
        await page.click("#previous");
        assert.doesNotMatch(await inspector.innerText(), /east/);
        await click("Add chart");
        assert.equal(await page.locator("#charts canvas").count(), 2);
        await page.locator("#charts canvas").first().click();
        assert.ok(Number(await page.inputValue("#time")) > 1);
        const download = page.waitForEvent("download");
        await click("Export CSV");
        assert.match((await download).suggestedFilename(), /\.csv$/);
        assert.deepEqual(errors, []);
    } finally {
        await browser.close();
    }
}

smoke();
