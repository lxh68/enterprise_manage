// Appended only by the isolated prototype asset host, never by the production server.
let marketingDemoBaseline = null;
globalThis.kulonMarketingDemo = {
  ready: () => templateReady && !loading && !!$('salesperson-select').value,
  markClean: () => { marketingDemoBaseline = JSON.stringify(collect()); },
  dirty: () => marketingDemoBaseline !== null && marketingDemoBaseline !== JSON.stringify(collect()),
  async apply(draft) {
    if (!draft || !availableTemplates.some(item => item.id === draft.template_id)) throw new Error('演示模板不可用');
    $('template-select').value = draft.template_id;
    await applyTemplate(draft.template_id, true);
    // A marketing draft changes copy only; current template owns product cards.
    if (draft.product_policy !== 'template_default') {
      const chosen = [];
      for (const model of draft.models) {
      const result = await api.products({q: model, imageOnly: 'false', limit: '20', offset: '0'});
      const product = result.products.find(item => item.model === model && item.brand === 'MEANWELL');
      if (!product) throw new Error('演示推荐型号未在目录中找到');
        chosen.push(product);
      }
      state.products = chosen;
    }
    $('company-name').value = draft.company;
    $('contact-name').value = draft.contact;
    $('market-name').value = draft.market;
    $('previous-count').value = '0';
    const copy = globalThis.kulonMarketing?.bodyCopy ? globalThis.kulonMarketing.bodyCopy(draft.content) : draft.content;
    for (const [name, value] of Object.entries(copy)) {
      if (fields[name]) $(fields[name]).value = value;
    }
    selected(); renderEmail();
    marketingDemoBaseline = JSON.stringify(collect());
    window.scrollTo(0, 0);
    document.querySelector('.email-stage').scrollTop = 0;
    globalThis.kulonMarketingDemoApplied = draft.company;
  }
};
