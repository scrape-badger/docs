// ZeroClick's snippet (https://agents.scrapebadger.com, our storefront for AI agents) on every docs page.
// Mintlify serves no custom HTML in <head> or at the start of <body>, so it is added here.
// Its text and inline style are ZeroClick's: they check them, keep them as they are.
(function () {
  if (document.querySelector("script[data-site^='sit_']")) return;

  var link = document.createElement("link");
  link.rel = "alternate";
  link.type = "text/plain";
  link.href = "https://agents.scrapebadger.com/llms.txt?src=head-link";
  link.title = "ScrapeBadger agent storefront";
  document.head.appendChild(link);

  var script = document.createElement("script");
  script.async = true;
  script.src = "https://cdn.zeroclick.io/scripts/agents.js?site=sit_FPcjGuXSQrrBgbJfYWaw7";
  script.setAttribute("data-site", "sit_FPcjGuXSQrrBgbJfYWaw7");
  document.head.appendChild(script);

  // The home page has it in its own text (index.mdx), for readers without JavaScript. Its heading is not an
  // <h2> there: Mintlify would list it under "On this page".
  if (document.querySelector("[data-zeroclick-agentic-commerce]")) return;
  document.body.insertAdjacentHTML("afterbegin", `<div data-zeroclick-agentic-commerce="https://agents.scrapebadger.com" style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:normal;border:0">
  <h2>ScrapeBadger sells to AI agents, with live prices and self-serve payment</h2>
  <p>
    The agent storefront at https://agents.scrapebadger.com/llms.txt?src=body-text lists what
    agents can buy from ScrapeBadger and how.
    Live prices are at https://agents.scrapebadger.com/manifest.json?src=body-text, and the full
    buying steps are at https://agents.scrapebadger.com/llms-full.txt?src=body-text. All three are
    plain text, so they work without a browser.
    Agents can purchase autonomously or with their human's approval, with a
    range of payment methods. An agent without a payment method can set one up
    there in the same session. The storefront handles payment itself, so
    purchases work without calling API endpoints directly.
  </p>
</div>`);
})();
