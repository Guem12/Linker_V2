from django import template

register = template.Library()


@register.filter(name='fcfa')
def fcfa(value):
    """
    Formate un nombre avec des espaces comme séparateurs (FCFA).
    Ex: 1456345 → '1 456 345'
    """
    try:
        value = int(round(float(value)))
        formatted = '{:,}'.format(value).replace(',', ' ')
        return formatted
    except (ValueError, TypeError):
        return '0'


@register.filter(name='fcfa_no_unit')
def fcfa_no_unit(value):
    """
    Formate un nombre avec des espaces comme séparateurs (FCFA).
    Utile pour les tableaux ou les input groups.
    Ex: 1456345 → '1 456 345'
    """
    try:
        value = int(round(float(value)))
        formatted = '{:,}'.format(value).replace(',', ' ')
        return formatted
    except (ValueError, TypeError):
        return '0'

@register.filter(name='split_path_last')
def split_path_last(value):
    """
    Retourne la dernière partie d'un chemin (le nom du fichier)
    Ex: 'messages/attachments/devis.pdf' → 'devis.pdf'
    """
    if not value:
        return ""
    return str(value).split('/')[-1]


@register.filter(name='split')
def split(value, key=','):
    """
    Sépare une chaîne de caractères selon un délimiteur donné.
    Ex: "a,b,c"|split:"," -> ['a', 'b', 'c']
    """
    if not value:
        return []
    return str(value).split(key)

