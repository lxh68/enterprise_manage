"""Installed module factories. New modules register here, not in menu rendering."""
def workbench_specs(app):
    # factory(parent), scroll-canvas attribute, on-show callback.
    # A fourth optional close() callback is invoked at application shutdown.
    specs = {
        'documents.quote': (app._setup_quotation_tab, 'quote_canvas', app._workbench_onshow_quote),
        'documents.pi': (app._setup_pi_tab, 'canvas', None),
        'documents.cipl': (app._setup_cipl_tab, 'cipl_canvas', app.cipl_component.on_show),
        'marketing.email': (app.email_component.setup, None, app.email_component.on_show),
        'marketing.acquisition': (app.marketing_component.setup, None, app.marketing_component.on_show),
        'marketing.private': (app.private_development_component.setup, None, app.private_development_component.on_show),
        'shipping.calculator': (app._setup_calc_tab, '_calc_canvas', None),
        'shipping.rates': (app._setup_freight_rates_tab, '_fr_canvas', app._workbench_onshow_freight_rates),
        'products.search': (app.search_model_component.setup, None, app.search_model_component.on_show),
        'bulletin.share': (app.bulletin_component.setup, None, app.bulletin_component.on_show),
        'opportunities.home': (app._setup_developing_module, None, None),
        'opportunities.follow': (app.opportunity_follow_component.setup, None, app.opportunity_follow_component.on_show),
        'marketing.customers': (app.opportunity_customers_component.setup, None, app.opportunity_customers_component.on_show),
        'social.home': (app._setup_developing_module, None, None),
    }
    for page, component in app.procurement_components.items():
        specs['procurement.' + page.replace('-', '_')] = (component.setup, None, component.on_show)
    for page, component in app.logistics_components.items():
        specs['logistics.' + page] = (component.setup, None, component.on_show)
    from core.module_catalog import EXTENSIONS
    from ui.extension_modules import extension_specs
    specs.update(extension_specs(app, EXTENSIONS))
    return specs
