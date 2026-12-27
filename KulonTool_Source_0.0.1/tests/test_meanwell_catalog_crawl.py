from tools.crawl_meanwell_catalog import parse_index, parse_detail, inventory


def test_index_preserves_compound_product_queries():
    raw = b'''<div class="list-product" id="cat"><h3>AC/DC</h3>
    <div class="list-item" id="series"><h4>UHP</h4><div class="pic"><img src="/Upload/UHP.png"></div>
    <a href="/webapp/product/search.aspx?prod=UHP-200(R)">UHP</a></div></div>'''
    result = parse_index(raw, 'https://www.meanwell.com.cn/productSeries.aspx')
    assert result['products'][0]['url'].endswith('prod=UHP-200(R)')


def test_report_labels_and_pdf_candidates_are_not_automatically_models():
    page = {'product': 'TEST-200', 'url': 'https://www.meanwell.com.cn/product',
            'categories': ['Power'], 'modelSource': 'report-menu',
            'explicitModels': ['TEST-200-12', 'TEST-200-12-rpt.pdf', 'NPB-450-12_NFC_Android']}
    candidate = {'product': 'LAD-600', 'url': page['url'], 'categories': ['Power'],
                 'localSpecification': 'LAD.pdf', 'explicitModels': ['LAD-600X'],
                 'modelSource': 'specification-candidate'}
    models, reviews, invalid = inventory({'products': [page, candidate]})
    assert [p['model'] for p in models] == ['TEST-200-12']
    assert len(invalid) == 2 and reviews[0]['product'] == 'LAD-600'


def test_udp_requires_all_three_literal_standard_models_in_specification():
    page = {'product': 'UDP-200', 'url': 'https://www.meanwell.com.cn/product',
            'categories': ['Display'], 'localSpecification': 'UDP.pdf',
            'modelSource': 'specification-candidate',
            'explicitModels': ['UDP-200', 'UDP-200R', 'UDP-200-4.2', 'UDP-200-4.6', 'UDP-200-5']}
    models, reviews, invalid = inventory({'products': [page]})
    assert [r['model'] for r in models] == ['UDP-200-4.2', 'UDP-200-4.6', 'UDP-200-5']
    assert not reviews and not invalid


def test_detail_can_retain_specification_without_any_report_models():
    spec, models, documents = parse_detail(
        b'<iframe class="desktop-pdf" src="../../upload/pdf/UDP-200/UDP-200-spec.pdf"></iframe><div id="pdf1"></div>',
        'UDP-200', 'https://www.meanwell.com/webapp/product/search.aspx?prod=UDP-200')
    assert spec == 'https://www.meanwell.com/upload/pdf/UDP-200/UDP-200-spec.pdf'
    assert models == [] and documents == []


def test_official_model_does_not_have_to_contain_digits():
    _, models, _ = parse_detail(b'<div id="pdf1"><a href="/rpt.pdf">RCP-MU</a></div>',
                                'RCP-MU', 'https://www.meanwell.com/product')
    assert models == ['RCP-MU']
