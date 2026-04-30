ALL_SERIES_QUERY = """
query AllSeries($tcgLanguageID: ID!) {
  blocs(tcgLanguageID: $tcgLanguageID) {
    series {
      id
      slug
    }
  }
}
"""

CARDS_WITH_MISSING_IMAGES_QUERY = """
query CardsWithMissingImages($first: Int!, $after: String, $serieIDs: [ID!], $resolution: ImageResolution) {
  cardsWithMissingImages(first: $first, after: $after, serieIDs: $serieIDs, resolution: $resolution) {
    edges {
      node {
        ... on PokemonCard { id slug }
        ... on EnergyCard  { id slug }
        ... on TrainerCard { id slug }
      }
      cursor
    }
    pageInfo {
      endCursor
      hasNextPage
    }
  }
}
"""

UPLOAD_CARD_IMAGE_FROM_URL_MUTATION = """
mutation UploadCardImageFromURL($cardID: ID!, $url: String!, $resolution: ImageResolution!) {
  uploadCardImageFromURL(cardID: $cardID, url: $url, resolution: $resolution) {
    ... on PokemonCard { id slug imageLow { uuid isOwn } imageHigh { uuid isOwn } }
    ... on EnergyCard  { id slug imageLow { uuid isOwn } imageHigh { uuid isOwn } }
    ... on TrainerCard { id slug imageLow { uuid isOwn } imageHigh { uuid isOwn } }
  }
}
"""
