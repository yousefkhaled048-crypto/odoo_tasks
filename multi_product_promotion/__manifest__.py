{
    'name': 'Multi Product Promotion',
    'version': '19.0.1.0.0',
    'category': 'Sales/Sales',
    'summary': 'One promotion with unlimited product rules (Buy X Get Y Free)',
    'depends': ['sale', 'sale_loyalty'],
    'data': [
        'security/ir.model.access.csv',
        'data/promo_data.xml',
        'views/promo_multi_program_views.xml',
        'views/promo_points_views.xml',
        'views/promo_menus.xml',
        'views/sale_order_views.xml',
    ],
    'installable': True,
    'application': False,
    'license': 'LGPL-3',
}